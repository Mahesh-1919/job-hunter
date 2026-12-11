"""Grounded answers for free-text application questions the profile does not cover.

The model may only use the profile and the resume. It must say when it does not
know, and then the field is left for you. Legal, eligibility and demographic
questions are never sent to a model at all.
"""

from __future__ import annotations

import re

from . import facts
from .llm import ask_json
from .models import Profile
from .prompts import ANSWER_SYSTEM

# Anything where a wrong answer is a legal or personal statement, not just a weak one.
FORBIDDEN = re.compile(
    r"authori[sz]|sponsor|visa|non-?compete|non-?solicit|agreement|criminal|convict|felony|"
    r"salary|compensation|expected pay|gender|race|ethnic|veteran|disabilit|pronoun|citizenship|"
    r"background check|relative|conflict of interest|clearance|government|legal|"
    r"signature|i certify|i agree|consent|acknowledge",
    re.I,
)
MAX_ANSWER = 700


def askable(label: str) -> bool:
    return bool(label.strip()) and not FORBIDDEN.search(label)


def make_answerer(llm, profile: Profile, resume_text: str):
    """Returns answer(labels) -> {label: text}. Only confident, grounded answers survive."""
    known = f"{profile.brief()}\n\nRESUME\n{resume_text}"

    def answer(labels: list[str]) -> dict[str, str]:
        labels = [l for l in labels if askable(l)][:8]
        if not labels:
            return {}
        listing = "\n".join(f"- {l}" for l in labels)
        try:
            data = ask_json(llm, ANSWER_SYSTEM, f"FACTS ABOUT THE CANDIDATE\n{known}\n\nQUESTIONS\n{listing}")
        except Exception:
            return {}
        out: dict[str, str] = {}
        allowed_numbers = facts.numbers_in(known)
        for label in labels:
            item = (data.get("answers") or {}).get(label)
            if not isinstance(item, dict) or not item.get("confident"):
                continue
            text = " ".join(str(item.get("answer") or "").split())
            if not text or len(text) > MAX_ANSWER:
                continue
            if facts.numbers_in(text) - allowed_numbers:  # an invented figure
                continue
            out[label] = text
        return out

    return answer
