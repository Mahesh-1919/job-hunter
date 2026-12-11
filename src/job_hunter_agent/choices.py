"""Option texts to pick in dropdowns, derived from profile.yaml facts.

Stored answers are sentences ("No visa sponsorship required."); a dropdown offers
"Yes" / "No" / "Decline to self-identify". These map the profile's real facts to
the option text we should look for, most specific first.
"""

from __future__ import annotations

import re

from .models import Profile

# Keys whose answer is a choice from a list rather than free text.
CHOICE_KEYS = {"sponsorship", "work_authorized", "relocation", "gender", "ethnicity", "veteran", "disability"}
# True only in your own country, so anywhere else a human decides.
JURISDICTION_KEYS = {"sponsorship", "work_authorized"}


def _yn(flag: bool) -> list[str]:
    return ["yes"] if flag else ["no"]


def choice_candidates(key: str, profile: Profile) -> list[str]:
    work = profile.work or {}
    answers = profile.answers or {}

    if key == "sponsorship":
        return _yn(bool(work.get("visa_sponsorship_required", False)))
    if key == "work_authorized":
        return ["yes"]  # only reached for jobs in your own country (see JURISDICTION_KEYS)
    if key == "relocation":
        return _yn(bool(work.get("relocation_ok", False)))
    if key == "gender":
        stated = answers.get("gender", "").strip()
        return [stated] if stated else ["decline", "prefer not"]
    if key == "ethnicity":
        return ["decline", "prefer not", "do not wish", "don't wish"]
    if key == "veteran":
        return ["not a veteran", "i am not", "no"]
    if key == "source":
        return ["job board", "online job", "internet", "career", "website", "other"]
    if key == "disability":
        return ["no, i do not", "no, i don't", "do not have", "don't have", "no"]
    return []


def range_option(texts: list[str], years: int) -> int | None:
    """Index of the option whose range covers `years` ("1-3 years", "5+", "Less than 1")."""
    for index, text in enumerate(texts):
        low = text.lower()
        nums = [int(n) for n in re.findall(r"\d+", text)]
        if not nums:
            continue
        if any(w in low for w in ("less than", "under", "fewer", "<")):
            if years < nums[0]:
                return index
        elif "+" in text or any(w in low for w in ("more than", "over", "at least", "or more")):
            if years >= nums[0]:
                return index
        elif len(nums) >= 2:
            if nums[0] <= years <= nums[1]:
                return index
        elif nums[0] == years:
            return index
    return None
