"""Per-application drafting: cover letter plus answers, constrained to the profile."""

from __future__ import annotations

import json

from .llm import ask_json
from .models import Job, Profile
from .prompts import DRAFTING_SYSTEM


def draft_application(llm, profile: Profile, job: Job, best_resume: str) -> dict:
    """Returns {cover_letter, answers, resume_variant}.

    Raises ValueError if the model replies with nothing parseable - the caller
    skips that job rather than queueing a blank application.
    """
    user = (
        f"CANDIDATE PROFILE\n{profile.brief()}\n\n"
        f"RESUME VARIANTS\n"
        + "\n".join(r.brief() for r in profile.resumes)
        + f"\n\nBEST RESUME FOR THIS JOB: {best_resume}\n\n"
        f"JOB\n{job.brief()}"
    )
    data = ask_json(llm, DRAFTING_SYSTEM, user)

    answers = data.get("answers") or {}
    if not isinstance(answers, dict):
        answers = {}
    answers = {str(k): str(v) for k, v in answers.items()}

    return {
        "cover_letter": str(data.get("cover_letter") or "").strip(),
        "answers": answers,
        "resume_variant": str(data.get("resume_variant") or best_resume),
    }


def answers_json(answers: dict) -> str:
    return json.dumps(answers, ensure_ascii=False)
