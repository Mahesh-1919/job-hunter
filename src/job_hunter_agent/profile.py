"""Load profile.yaml and the resume variants it references."""

from __future__ import annotations

from pathlib import Path

import yaml

from .models import Profile, ResumeVariant

# Sources that exist but are off unless you opt in, because they need a real
# browser session or they break often.
DEFAULT_SOURCES = {
    "remotive": True,
    "remoteok": True,
    "arbeitnow": True,
    "jobicy": True,
    "hackernews": True,
    "yc": True,
    "greenhouse": True,
    "lever": True,
    "ashby": True,
}

# Cap per resume so a 12-page CV does not blow the scoring prompt.
_TEXT_LIMIT = 6000


def _pdf_text(path: Path) -> str:
    try:
        from pypdf import PdfReader
    except ImportError:  # pragma: no cover
        return ""
    if not path.exists():
        return ""
    try:
        reader = PdfReader(str(path))
        return "\n".join((p.extract_text() or "") for p in reader.pages)[:_TEXT_LIMIT]
    except Exception as exc:  # a corrupt PDF must not kill the whole hunt
        print(f"  ! could not read {path}: {exc}")
        return ""


def load_profile(path: str = "profile.yaml") -> Profile:
    file = Path(path)
    if not file.exists():
        raise SystemExit(
            f"{path} not found.\n"
            f"  cp profile.example.yaml {path}   # then fill it in"
        )

    data = yaml.safe_load(file.read_text()) or {}
    root = file.parent

    name = data.get("name") or {}
    contact = data.get("contact") or {}

    resumes: list[ResumeVariant] = []
    for spec in data.get("resumes") or []:
        pdf = root / spec["file"]
        text = _pdf_text(pdf)
        if not text:
            print(f"  ! no text from {pdf} - it will still be attached, just not scored on")
        resumes.append(
            ResumeVariant(
                name=spec["name"],
                path=pdf,
                tags=list(spec.get("tags") or []),
                text=text,
            )
        )

    resume_tex = data.get("resume_tex") or "resumes/master.tex"
    if not resumes and (root / resume_tex).exists():
        from .latex_resume import plain_text

        # One LaTeX master. Its text is what the fit-scorer reads.
        resumes.append(ResumeVariant(
            name="master", path=root / resume_tex,
            text=plain_text((root / resume_tex).read_text())[:_TEXT_LIMIT],
        ))

    sources = dict(DEFAULT_SOURCES)
    sources.update(data.get("sources") or {})

    return Profile(
        first_name=name.get("first", ""),
        last_name=name.get("last", ""),
        email=contact.get("email", ""),
        phone=contact.get("phone", ""),
        location=contact.get("location", ""),
        links=contact.get("links") or {},
        summary=data.get("summary", ""),
        years_experience=int(data.get("years_experience") or 0),
        target_roles=list(data.get("target_roles") or []),
        skills=list(data.get("skills") or []),
        skills_extra=list(data.get("skills_extra") or []),
        avoid=list(data.get("avoid") or []),
        work=data.get("work") or {},
        answers={k: str(v) for k, v in (data.get("answers") or {}).items()},
        resumes=resumes,
        sources=sources,
        resume_tex=resume_tex,
        country=contact.get("country", ""),
        current_title=str(data.get("current_title") or ""),
        current_company=str(data.get("current_company") or ""),
    )
