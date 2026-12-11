"""Read a LaTeX resume as a set of addressable, editable regions.

The tailoring step never rewrites the file. It sends back {region id: new text}
and this module splices each one into the original at its exact position, so
the preamble, layout, spacing and every untouched line stay byte-identical.

Region ids:
    summary            the Professional Summary paragraph
    skills.<Label>     one line of the skills block, e.g. skills.Backend
    exp1.b3            third bullet of the first \\resumeSubheading entry
    proj2.b1           first bullet of the second \\resumeProject entry
"""

from __future__ import annotations

import re
import shutil
import subprocess
import unicodedata
from dataclasses import dataclass
from pathlib import Path


@dataclass
class Region:
    id: str
    start: int
    end: int
    text: str
    label: str = ""  # entry or skill-line name, shown to the LLM as context


@dataclass
class ParsedResume:
    tex: str
    regions: dict[str, Region]

    def editable(self) -> dict[str, str]:
        return {rid: r.text for rid, r in self.regions.items()}


# ---------------------------------------------------------------------- parsing


def _mask_comments(tex: str) -> str:
    """Blank out %-comment lines and the whole preamble, keeping every offset the same.

    The preamble defines \\resumeProject etc. with \\newcommand; without masking it,
    those definitions look like real entries.
    """
    out = re.sub(r"(?m)^[ \t]*%.*$", lambda m: " " * len(m.group()), tex)
    doc = out.find("\\begin{document}")
    if doc > 0:
        out = " " * doc + out[doc:]
    return out


def _braced(text: str, pos: int) -> tuple[str, int] | None:
    """Read one balanced {...} group at or after pos (skipping whitespace)."""
    i = pos
    while i < len(text) and text[i].isspace():
        i += 1
    if i >= len(text) or text[i] != "{":
        return None
    depth = 0
    for j in range(i, len(text)):
        c = text[j]
        if c == "\\":
            continue
        prev = text[j - 1] if j else ""
        if prev == "\\":
            continue
        if c == "{":
            depth += 1
        elif c == "}":
            depth -= 1
            if depth == 0:
                return text[i + 1 : j], j + 1
    return None


def _strip(span_text: str, start: int) -> tuple[str, int, int]:
    body = span_text.strip()
    lead = len(span_text) - len(span_text.lstrip())
    return body, start + lead, start + lead + len(body)


def _entry_name(masked: str, upto: int) -> tuple[str, str]:
    """The nearest \\resumeSubheading / \\resumeProject before `upto`."""
    best = None
    for m in re.finditer(r"\\(resumeSubheading|resumeProject)\b", masked[:upto]):
        best = m
    if not best:
        return "", ""
    args, pos = [], best.end()
    for _ in range(4):
        got = _braced(masked, pos)
        if not got:
            break
        args.append(got[0])
        pos = got[1]
    kind = "exp" if best.group(1) == "resumeSubheading" else "proj"
    if kind == "exp" and len(args) >= 3:
        name = f"{args[0]} at {args[2]}"
    else:
        name = args[0] if args else ""
    return kind, re.sub(r"\s+", " ", name).strip()


def parse(tex: str) -> ParsedResume:
    masked = _mask_comments(tex)
    regions: dict[str, Region] = {}

    # summary: from the Professional Summary heading to the next \vspace / % / \section
    m = re.search(r"\\section\{.*?Professional Summary.*?\}\}?[^\n]*\n", masked, re.S)
    if m:
        end = re.search(r"\n[ \t]*(\\vspace|\\section|%|\\begin)", masked[m.end():])
        stop = m.end() + (end.start() if end else len(masked) - m.end())
        body, s, e = _strip(tex[m.end():stop], m.end())
        if body:
            regions["summary"] = Region("summary", s, e, body, "Professional Summary")

    # skills: every "\textbf{Label:} value \\" line in the Technical Skills section
    sk = re.search(r"\\section\{.*?Technical Skills.*?\}\}?", masked, re.S)
    if sk:
        nxt = re.search(r"\\section\{", masked[sk.end():])
        block_end = sk.end() + (nxt.start() if nxt else len(masked) - sk.end())
        for line in re.finditer(r"\\textbf\{([^}:]+):\}([^\n]*)", masked[sk.end():block_end]):
            value = line.group(2)
            value = re.sub(r"\s*\\\\\s*$", "", value)
            offset = sk.end() + line.start(2)
            body, s, e = _strip(tex[offset : offset + len(value)], offset)
            if body:
                label = line.group(1).strip()
                regions[f"skills.{label}"] = Region(f"skills.{label}", s, e, body, label)

    # bullets: each \resumeItemListStart ... \resumeItemListEnd block
    counters = {"exp": 0, "proj": 0}
    last_entry_pos = -1
    for block in re.finditer(r"\\resumeItemListStart(.*?)\\resumeItemListEnd", masked, re.S):
        kind, name = _entry_name(masked, block.start())
        if not kind:
            continue
        # a new entry = a new counter bump, keyed by where that entry header sits
        header = max(
            (h.start() for h in re.finditer(r"\\(?:resumeSubheading|resumeProject)\b", masked[: block.start()])),
            default=-1,
        )
        if header != last_entry_pos:
            counters[kind] += 1
            last_entry_pos = header
        base = f"{kind}{counters[kind]}"

        body_start = block.start(1)
        items = list(re.finditer(r"\\item\b", masked[body_start : block.end(1)]))
        for n, item in enumerate(items, 1):
            s0 = body_start + item.end()
            e0 = body_start + (items[n].start() if n < len(items) else len(block.group(1)))
            body, s, e = _strip(tex[s0:e0], s0)
            if body:
                rid = f"{base}.b{n}"
                regions[rid] = Region(rid, s, e, body, name)

    return ParsedResume(tex=tex, regions=regions)


# ---------------------------------------------------------------------- editing

_UNESCAPED = re.compile(r"(?<!\\)([%&#_$])")


_PUNCT = str.maketrans({
    "\u2010": "-", "\u2011": "-", "\u2012": "-", "\u2013": "-", "\u2014": "-", "\u2212": "-",
    "\u2018": "'", "\u2019": "'", "\u201c": '"', "\u201d": '"', "\u00a0": " ", "\u202f": " ",
    "\u2026": "...",
})


def ascii_punct(text: str) -> str:
    """LLMs love non-breaking hyphens and curly quotes. They break keyword matching
    ("cloud\u2011native" != "cloud-native") and may not exist in the PDF font."""
    return text.translate(_PUNCT)


def latex_safe(text: str) -> str:
    """Escape the characters an LLM routinely forgets to escape."""
    return _UNESCAPED.sub(r"\\\1", ascii_punct(text).strip())


def braces_balanced(text: str) -> bool:
    depth = 0
    for i, c in enumerate(text):
        if i and text[i - 1] == "\\":
            continue
        depth += (c == "{") - (c == "}")
        if depth < 0:
            return False
    return depth == 0


def apply_edits(parsed: ParsedResume, edits: dict[str, str]) -> str:
    """Splice edits into the original text. Unknown ids and broken LaTeX are errors."""
    for rid, new in edits.items():
        if rid not in parsed.regions:
            raise KeyError(f"unknown region {rid!r}")
        if not braces_balanced(new):
            raise ValueError(f"{rid}: unbalanced braces in edit")

    out = parsed.tex
    for rid in sorted(edits, key=lambda r: parsed.regions[r].start, reverse=True):
        region = parsed.regions[rid]
        out = out[: region.start] + latex_safe(edits[rid]) + out[region.end :]
    return out


# ------------------------------------------------------------ text for scoring

_SIMPLE_DROP = re.compile(r"\\(vspace|hspace|raisebox|definecolor)\*?(\[[^\]]*\])?(\{[^{}]*\})*")


def plain_text(tex: str) -> str:
    """Approximation of what a parser extracts from the compiled PDF.

    Used when no LaTeX compiler is around, and in tests. The real check is
    `pdf_text()` on the actual PDF; this exists so the loop can run anywhere.
    """
    body = _mask_comments(tex)
    if "\\begin{document}" in body:
        body = body.split("\\begin{document}", 1)[1].split("\\end{document}", 1)[0]
    body = re.sub(r"\\href\{[^}]*\}", "", body)
    body = _SIMPLE_DROP.sub(" ", body)
    body = re.sub(r"\\fa[A-Za-z]+", " ", body)
    body = re.sub(r"\\(begin|end)\{[^}]*\}(\[[^\]]*\])?", " ", body)
    body = re.sub(r"\\(fontfamily|textcolor)\{[^}]*\}", " ", body)
    body = body.replace("\\ ", " ")
    body = body.replace("\\\\", "\n").replace("\\%", "%").replace("\\&", "&")
    body = re.sub(r"\\section", "\n", body)
    body = re.sub(r"\\(resumeSubheading|resumeProject)", "\n", body)
    body = re.sub(r"\\item\b", "\n", body)
    body = body.replace("}{", " | ")
    body = re.sub(r"\\[A-Za-z]+\*?", " ", body)
    body = re.sub(r"[{}~]", " ", body)
    body = re.sub(r"[ \t]+", " ", body)
    return re.sub(r"\n\s*\n+", "\n", body).strip()


# -------------------------------------------------------------------- compiling


def find_compiler() -> list[str] | None:
    if shutil.which("tectonic"):
        return ["tectonic", "-X", "compile", "--keep-logs"]
    if shutil.which("pdflatex"):
        return ["pdflatex", "-interaction=nonstopmode", "-halt-on-error"]
    return None


def compile_pdf(tex_path: Path, outdir: Path | None = None) -> Path:
    """Compile to PDF. Raises RuntimeError with the compiler tail on failure."""
    cmd = find_compiler()
    if cmd is None:
        raise RuntimeError("no LaTeX compiler found - install tectonic (sudo pacman -S tectonic)")
    outdir = outdir or tex_path.parent
    outdir.mkdir(parents=True, exist_ok=True)
    if cmd[0] == "tectonic":
        full = cmd + ["--outdir", str(outdir), str(tex_path)]
    else:
        full = cmd + ["-output-directory", str(outdir), str(tex_path)]
    proc = subprocess.run(full, capture_output=True, text=True, timeout=600)  # first run downloads packages
    pdf = outdir / (tex_path.stem + ".pdf")
    if proc.returncode != 0 or not pdf.exists():
        tail = (proc.stdout + proc.stderr)[-800:]
        raise RuntimeError(f"LaTeX compile failed:\n{tail}")
    return pdf


def pdf_text(pdf: Path) -> str:
    """Text as an ATS would extract it.

    poppler's pdftotext first: pypdf splits kerned pairs ("AWS" -> "A WS"), which
    would hide real keywords. NFKC folds ligatures ("\ufb01" -> "fi") so
    "Configured" is still found.
    """
    text = ""
    if shutil.which("pdftotext"):
        proc = subprocess.run(["pdftotext", "-layout", str(pdf), "-"], capture_output=True, text=True)
        if proc.returncode == 0:
            text = proc.stdout
    if not text.strip():
        from pypdf import PdfReader

        text = "\n".join((p.extract_text() or "") for p in PdfReader(str(pdf)).pages)
    return unicodedata.normalize("NFKC", text)
