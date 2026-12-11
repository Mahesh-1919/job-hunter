"""The two shapes the rest of the code talks about: a Job and a Profile."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path


@dataclass
class Job:
    source: str
    external_id: str
    title: str
    company: str
    url: str
    location: str = ""
    remote: bool = False
    salary: str = ""
    description: str = ""
    ats: str = ""  # greenhouse | lever | ashby | "" (native web form)
    posted_at: str = ""
    tags: list[str] = field(default_factory=list)

    @property
    def key(self) -> str:
        return f"{self.source}:{self.external_id}"

    def brief(self, desc_chars: int = 1500) -> str:
        """Compact text block handed to the scoring LLM."""
        parts = [
            f"Title: {self.title}",
            f"Company: {self.company}",
            f"Location: {self.location or 'unspecified'}",
            f"Remote: {'yes' if self.remote else 'no'}",
        ]
        if self.salary:
            parts.append(f"Salary: {self.salary}")
        if self.tags:
            parts.append("Tags: " + ", ".join(str(t) for t in self.tags[:12]))
        if self.description:
            parts.append(f"Description: {self.description[:desc_chars]}")
        return "\n".join(parts)


@dataclass
class ResumeVariant:
    name: str
    path: Path
    tags: list[str] = field(default_factory=list)
    text: str = ""

    def brief(self) -> str:
        return f"- {self.name} ({', '.join(self.tags)}): {self.text[:3000]}"


@dataclass
class Profile:
    first_name: str
    last_name: str
    email: str
    phone: str
    location: str
    links: dict[str, str]
    summary: str
    years_experience: int
    target_roles: list[str]
    skills: list[str]
    avoid: list[str]
    work: dict
    answers: dict[str, str]
    resumes: list[ResumeVariant]
    sources: dict[str, bool]
    resume_tex: str = "resumes/master.tex"
    country: str = ""
    current_title: str = ""
    current_company: str = ""
    skills_extra: list[str] = field(default_factory=list)  # known but not on the resume; the tailor may claim these

    @property
    def full_name(self) -> str:
        return f"{self.first_name} {self.last_name}".strip()

    def resume(self, name: str | None) -> ResumeVariant | None:
        for r in self.resumes:
            if r.name == name:
                return r
        return self.resumes[0] if self.resumes else None

    def scoring_brief(self) -> str:
        """Just what a fit score needs. Form answers and contact details only burn tokens."""
        w = self.work or {}
        conditions = "; ".join(f"{k}={v}" for k, v in w.items() if v not in (None, "") and k != "expected_comp")
        return (
            f"YEARS OF EXPERIENCE: {self.years_experience}\n"
            f"TARGET ROLES: {', '.join(self.target_roles)}\n"
            f"SKILLS: {', '.join(self.skills + self.skills_extra)}\n"
            f"AVOID: {', '.join(self.avoid)}\n"
            f"CONDITIONS: {conditions}\n"
            f"SUMMARY: {' '.join(self.summary.split())}"
        )

    def brief(self) -> str:
        """What the LLM is allowed to know about the candidate."""
        answers = "\n".join(f"  {k}: {v.strip()}" for k, v in self.answers.items() if v.strip())
        work = "\n".join(f"  {k}: {v}" for k, v in self.work.items() if v not in (None, ""))
        links = "\n".join(f"  {k}: {v}" for k, v in self.links.items())
        return f"""NAME: {self.full_name}
EMAIL: {self.email}
PHONE: {self.phone}
LOCATION: {self.location}
LINKS:
{links}
YEARS OF EXPERIENCE: {self.years_experience}
TARGET ROLES: {', '.join(self.target_roles)}
SKILLS: {', '.join(self.skills)}
SUMMARY: {self.summary.strip()}
WORK CONDITIONS:
{work}
READY-MADE ANSWERS:
{answers}"""
