"""Tailor the LaTeX master to one job, honestly.

    baseline PDF -> ATS score -> which missing keywords are TRUE for you?
        -> LLM edits (only if there is something true to add)
        -> guard (no invented skills or numbers) -> splice -> compile
        -> page limit -> ATS score again

The master file is never modified. Output goes to data/tailored/<job>/.
Keywords the JD wants that you do not have are reported as gaps, never faked.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path

from pypdf import PdfReader

from . import facts
from .ats import AtsResult, contains, normalize, score_resume, supported_by
from .jd import JobDescription
from .latex_resume import ParsedResume, apply_edits, ascii_punct, compile_pdf, parse, pdf_text
from .llm import ask_json
from .prompts import TAILOR_SYSTEM

GROWTH_LIMIT = 1.15  # an edited region may be at most 15% longer than the original
_LANGUAGES = {"sql", "python", "javascript", "typescript", "java", "go", "golang", "rust",
              "c", "c++", "c#", "kotlin", "swift", "php", "ruby", "scala", "bash"}


@dataclass
class TailorResult:
    out_dir: Path
    tex_path: Path
    pdf_path: Path
    before: AtsResult
    after: AtsResult
    edits: dict[str, str] = field(default_factory=dict)
    added: list[str] = field(default_factory=list)
    gaps: list[str] = field(default_factory=list)  # JD wants it, you do not have it
    notes: list[str] = field(default_factory=list)


def _pages(pdf: Path) -> int:
    return len(PdfReader(str(pdf)).pages)


def _addable(missing: list[str], allowed: list[str]) -> list[str]:
    """Missing JD keywords that the candidate has declared they really know."""
    return [m for m in missing if supported_by(m, allowed)]


def _prompt(parsed: ParsedResume, jd: JobDescription, addable: list[str], feedback: list[str]) -> str:
    regions = "\n".join(f"{rid}: {text}" for rid, text in parsed.editable().items() if rid != "summary")
    msg = (
        f"JOB TITLE: {jd.title}\n"
        f"ADDABLE KEYWORDS: {', '.join(addable) or '(none)'}\n"
        f"JOB REQUIRES: {', '.join(jd.required)}\n\n"
        f"RESUME REGIONS\n{regions}"
    )
    if feedback:
        msg += "\n\nYOUR PREVIOUS ATTEMPT WAS REJECTED:\n- " + "\n- ".join(feedback) + "\nFix these and try again."
    return msg


def _filter(parsed: ParsedResume, edits: dict, jd_terms: list[str], allowed: list[str]) -> tuple[dict, list[str]]:
    """Keep only edits that pass the guard and the length cap. Returns (kept, problems)."""
    kept, problems = {}, []
    for rid, new in edits.items():
        if rid not in parsed.regions or rid == "summary" or not isinstance(new, str) or not new.strip():
            problems.append(f"{rid}: unknown, empty, or not editable")
            continue
        new = ascii_punct(new).strip()
        old = parsed.regions[rid].text
        if len(new) > len(old) * GROWTH_LIMIT + 8:
            problems.append(f"{rid}: {len(new)} chars vs original {len(old)} - too long, must stay within 15%")
            continue
        issues = facts.check_edits(parsed, {rid: new}, jd_terms, allowed)
        if issues:
            problems.extend(issues)
            continue
        kept[rid] = new
    return kept, problems


def _append_skills(parsed: ParsedResume, edits: dict[str, str], keywords: list[str]) -> list[str]:
    """Deterministic fallback: put a declared-but-missing skill on the right skills line."""
    skill_ids = [r for r in parsed.regions if r.startswith("skills.")]
    if not skill_ids:
        return []
    added = []
    for kw in keywords:
        current = " ".join(edits.get(r, parsed.regions[r].text) for r in skill_ids)
        if contains(normalize(current), kw):
            continue
        langs = next((r for r in skill_ids if r.lower().endswith("languages")), None)
        other = next((r for r in skill_ids if r.lower().endswith("others")), skill_ids[-1])
        target = langs if (normalize(kw) in _LANGUAGES and langs) else other
        base = edits.get(target, parsed.regions[target].text)
        edits[target] = f"{base}, {kw}"
        added.append(kw)
    return added


def tailor(llm, master: Path, jd: JobDescription, allowed: list[str], out_dir: Path) -> TailorResult:
    out_dir.mkdir(parents=True, exist_ok=True)
    tex = master.read_text()
    parsed = parse(tex)
    jd_terms = jd.required + jd.preferred

    base_tex = out_dir / "baseline.tex"
    base_tex.write_text(tex)
    base_pdf = compile_pdf(base_tex, out_dir)
    base_pages = _pages(base_pdf)
    before = score_resume(pdf_text(base_pdf), jd.required, jd.preferred, jd.title)

    result = TailorResult(out_dir, base_tex, base_pdf, before, before)
    addable = _addable(before.missing, allowed)
    result.gaps = [m for m in before.missing if m not in addable]

    if not addable:
        result.notes.append("nothing true to add - resume already covers every keyword you actually have")
        return _finish(result, parsed, {}, jd, base_pages, out_dir)

    edits: dict[str, str] = {}
    feedback: list[str] = []
    for attempt in range(2):
        try:
            data = ask_json(llm, TAILOR_SYSTEM, _prompt(parsed, jd, addable, feedback))
        except Exception as exc:
            result.notes.append(f"LLM edit failed ({exc}); used deterministic skill insertion only")
            break
        raw = data.get("edits") if isinstance(data, dict) else None
        kept, problems = _filter(parsed, raw if isinstance(raw, dict) else {}, jd_terms, allowed)
        edits = kept
        if not problems:
            break
        feedback = problems
        result.notes.append(f"attempt {attempt + 1} rejected {len(problems)} edit(s): " + "; ".join(problems[:3]))

    return _finish(result, parsed, edits, jd, base_pages, out_dir, addable)


def _finish(result, parsed, edits, jd, base_pages, out_dir, addable=()):
    # Guarantee: every declared skill the JD wants ends up on the resume, even if the LLM flubbed it.
    text_now = normalize(" ".join(edits.get(r, g.text) for r, g in parsed.regions.items()))
    still = [k for k in addable if not contains(text_now, k)]
    _append_skills(parsed, edits, still)

    if not edits:
        return result

    for attempt in ("full", "skills-only"):
        use = edits if attempt == "full" else {r: t for r, t in edits.items() if r.startswith("skills.")}
        tex_path = out_dir / "resume.tex"
        tex_path.write_text(apply_edits(parsed, use))
        try:
            pdf = compile_pdf(tex_path, out_dir)
        except RuntimeError as exc:
            result.notes.append(f"{attempt} edits did not compile: {str(exc)[:200]}")
            continue
        if _pages(pdf) > base_pages:
            result.notes.append(f"{attempt} edits pushed the resume to {_pages(pdf)} pages - trying smaller change")
            continue
        after = score_resume(pdf_text(pdf), jd.required, jd.preferred, jd.title)
        if after.score < result.before.score:
            result.notes.append(f"{attempt} edits lowered the score - discarded")
            continue
        result.tex_path, result.pdf_path, result.after, result.edits = tex_path, pdf, after, use
        result.added = [m for m in result.before.missing if m not in after.missing]
        result.gaps = list(after.missing)
        (out_dir / "report.json").write_text(json.dumps({
            "jd_title": jd.title,
            "before": result.before.score, "after": after.score,
            "added": result.added, "gaps": result.gaps, "edits": use, "notes": result.notes,
        }, indent=2, ensure_ascii=False))
        return result

    result.notes.append("no safe edit survived - the baseline resume is the best honest version")
    return result
