"""Batched fit scoring."""

from __future__ import annotations

from .llm import ask_json
from .models import Job, Profile
from .prompts import SCORING_SYSTEM

BATCH = 20  # jobs per LLM call - keeps each prompt inside a sane window


def _chunks(items: list, size: int):
    for i in range(0, len(items), size):
        yield items[i : i + size]


def _user_prompt(profile: Profile, jobs: list[Job]) -> str:
    resumes = "\n".join(r.brief() for r in profile.resumes) or "(none provided)"
    blocks = "\n\n".join(f"JOB KEY: {j.key}\n{j.brief()}" for j in jobs)
    return (
        f"CANDIDATE PROFILE\n{profile.brief()}\n\n"
        f"RESUME VARIANTS\n{resumes}\n\n"
        f"JOBS\n{blocks}"
    )


def score_jobs(llm, profile: Profile, jobs: list[Job]) -> dict[str, dict]:
    """Returns {job key: {score, reasons, missing, best_resume}}."""
    scores: dict[str, dict] = {}
    for chunk in _chunks(jobs, BATCH):
        try:
            data = ask_json(llm, SCORING_SYSTEM, _user_prompt(profile, chunk))
        except Exception as exc:
            # One bad reply must not lose the whole harvest.
            print(f"  ! scoring batch unusable: {exc}")
            continue
        for key, value in (data.get("results") or {}).items():
            if not isinstance(value, dict):
                continue
            scores[key] = {
                "score": int(value.get("score") or 0),
                "reasons": str(value.get("reasons") or ""),
                "missing": [str(m) for m in (value.get("missing") or [])],
                "best_resume": str(value.get("best_resume") or ""),
            }
    return scores
