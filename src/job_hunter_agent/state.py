from __future__ import annotations

import sqlite3
from typing import Any, TypedDict

from .models import Job, Profile


class HuntState(TypedDict, total=False):
    llm: Any
    conn: sqlite3.Connection
    profile: Profile

    # run options
    sources: list[str]
    min_score: int

    # pipeline
    jobs: list[Job]
    job_ids: dict[str, int]
    scores: dict[str, dict]
    shortlist: list[Job]
    queued: list[int]
