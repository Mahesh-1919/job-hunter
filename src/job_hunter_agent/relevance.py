"""Free, local filters that run before any LLM token is spent.

On Groq's free tier the budget is tokens-per-minute, so the cheapest job to score
is the one we never send. Two rules, both derived from profile.yaml:

  * the title must look like one of your target roles
  * no senior/lead/manager roles when you have under ~4 years of experience
"""

from __future__ import annotations

import re

_SENIOR = re.compile(
    r"\b(senior|sr\.?|staff|principal|lead|head of|director|vp|manager|architect|distinguished)\b", re.I
)
_JUNIOR_OK = re.compile(r"\b(intern|internship|trainee)\b", re.I)
_ENGINEER = re.compile(r"\b(engineer|developer|sde|swe|programmer)\b", re.I)
_DOMAIN = re.compile(
    r"\b(software|backend|back[- ]end|full[- ]?stack|frontend|front[- ]end|web|api|platform|"
    r"application|sde|swe|node|python|typescript|javascript|react|product engineer|"
    r"mobile|react native)\b", re.I,
)


def title_relevant(title: str, target_roles: list[str]) -> bool:
    t = (title or "").lower()
    if any(role.lower() in t for role in target_roles):
        return True
    return bool(_ENGINEER.search(t) and _DOMAIN.search(t))


def too_senior(title: str, years_experience: int) -> bool:
    return years_experience < 4 and bool(_SENIOR.search(title or ""))


def worth_scoring(title: str, target_roles: list[str], years_experience: int) -> str | None:
    """Returns the reason to drop the job, or None if it should go on to scoring."""
    if _JUNIOR_OK.search(title or ""):
        return "intern"
    if too_senior(title, years_experience):
        return "senior"
    if not title_relevant(title, target_roles):
        return "off-role"
    return None
