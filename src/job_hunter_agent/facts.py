"""The no-fabrication guard.

An edit may reword and re-emphasise. It may not claim something new. Two
deterministic checks, so the guarantee does not depend on the LLM behaving:

  1. Keywords: if an edit introduces a JD keyword that is absent from the
     resume, that keyword must be in the allowed set (profile.yaml `skills`
     / `skills_extra` - things you really know but your resume omits).
  2. Numbers: an edit may not contain a number (30%, 25%, 2 years...) that is
     not already somewhere in the resume. Metrics are the easiest thing to invent.
"""

from __future__ import annotations

import re

from .ats import contains, normalize, supported_by
from .latex_resume import ParsedResume, plain_text

_NUMBER = re.compile(r"\d+(?:\.\d+)?")


def numbers_in(text: str) -> set[str]:
    return set(_NUMBER.findall(text))


def skill_terms(parsed: ParsedResume) -> list[str]:
    """Every technology the resume lists in its skills block ("AWS", "Next.js", "Prisma ORM"...)."""
    terms: list[str] = []
    for rid, region in parsed.regions.items():
        if rid.startswith("skills."):
            for item in re.split(r"[,()]", region.text):
                item = re.sub(r"\\[a-zA-Z]+", "", item).strip()
                if len(item) > 1:
                    terms.append(item)
    return terms


def check_edits(
    parsed: ParsedResume,
    edits: dict[str, str],
    jd_terms: list[str],
    allowed: list[str] | None = None,
) -> list[str]:
    """Return a list of problems. Empty means the edits are safe to apply."""
    resume_text = normalize(plain_text(parsed.tex))
    resume_numbers = numbers_in(plain_text(parsed.tex))
    allowed = allowed or []
    problems: list[str] = []
    keep = skill_terms(parsed)

    for rid, new in edits.items():
        if rid not in parsed.regions:
            problems.append(f"{rid}: no such region")
            continue
        new_text = normalize(new)
        old_text = normalize(parsed.regions[rid].text)

        # Rewording must not delete a technology the region already named.
        for term in keep:
            if contains(old_text, term) and not contains(new_text, term):
                problems.append(f"{rid}: dropped {term!r}, which was already there - keep it")

        for num in sorted(numbers_in(new) - resume_numbers):
            problems.append(f"{rid}: invented number {num!r} (not in the resume)")

        for term in jd_terms:
            if not contains(new_text, term):
                continue
            if contains(resume_text, term):
                continue  # already truthfully on the resume
            if supported_by(term, allowed + [resume_text]):
                continue
            problems.append(f"{rid}: claims {term!r}, which is not in your resume or skills")

    return problems
