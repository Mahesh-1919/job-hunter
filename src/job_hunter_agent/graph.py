"""The hunt pipeline.

    hunt -> dedupe -> score -> shortlist -> tailor -> enqueue -> END

tailor = full JD -> keywords -> tailored LaTeX resume -> PDF -> ATS before/after.

Deliberately ends at "enqueue". Submitting an application is a separate,
explicit command (`jobhunter approve`) - nothing in this graph can send anything.
"""

from __future__ import annotations

from langgraph.graph import END, START, StateGraph

import hashlib
import json
import re
import shutil
from pathlib import Path

from . import db, scoring
from . import jd as jdmod
from .tailor import tailor
from .dedupe import normalize_url
from .relevance import worth_scoring
from .models import Job
from .sources import resolve
from .state import HuntState


def hunt_node(state: HuntState) -> dict:
    profile = state["profile"]
    sources = resolve(state.get("sources"), profile.sources)

    jobs: list[Job] = []
    for source in sources:
        label = f"{source.name} (fragile)" if source.fragile else source.name
        print(f"  · {label:<24}", end="", flush=True)
        found = source.fetch(profile)
        print(f"{len(found):>5} jobs")
        jobs.extend(found)

    print(f"  → {len(jobs)} raw jobs")
    return {"jobs": jobs}


def dedupe_node(state: HuntState) -> dict:
    conn = state["conn"]
    profile = state["profile"]
    # Local sets, not a snapshot: a source can repeat itself within one batch
    # (Lever returned 44 duplicates for a single employer), and those must not
    # be scored twice.
    seen_keys = db.seen_keys(conn)
    seen_urls = db.seen_urls(conn)
    avoid = [a.lower() for a in profile.avoid]

    kept: list[Job] = []
    job_ids: dict[str, int] = {}
    dropped_seen = dropped_avoid = 0
    dropped_role: dict[str, int] = {}

    for job in state["jobs"]:
        if not job.title or not job.url:
            continue
        url = normalize_url(job.url)
        if job.key in seen_keys or url in seen_urls:
            dropped_seen += 1
            continue
        if avoid and any(a in f"{job.title} {job.company}".lower() for a in avoid):
            dropped_avoid += 1
            continue

        reason = worth_scoring(job.title, profile.target_roles, profile.years_experience)
        if reason:
            dropped_role[reason] = dropped_role.get(reason, 0) + 1
            continue

        kept.append(job)
        seen_keys.add(job.key)
        seen_urls.add(url)
        # Upsert now, not after scoring, so anything already harvested is never
        # paid for with LLM tokens again - even if it scores below the floor.
        job_ids[job.key] = db.upsert_job(conn, job)

    conn.commit()
    if dropped_seen or dropped_avoid or dropped_role:
        extra = ", ".join(f"{n} {why}" for why, n in dropped_role.items())
        print(f"  → {len(kept)} new ({dropped_seen} already seen, {dropped_avoid} avoided" + (f", dropped: {extra}" if extra else "") + ")")
    else:
        print(f"  → {len(kept)} new")
    return {"jobs": kept, "job_ids": job_ids}


def score_node(state: HuntState) -> dict:
    jobs = state["jobs"]
    if not jobs:
        return {"scores": {}}
    print(f"  · scoring {len(jobs)} jobs...", flush=True)
    scores = scoring.score_jobs(state["llm"], state["profile"], jobs)
    print(f"  → {len(scores)} scored")
    return {"scores": scores}


def shortlist_node(state: HuntState) -> dict:
    floor = state.get("min_score", 70)
    kept = [
        job
        for job in state["jobs"]
        if state["scores"].get(job.key, {}).get("score", 0) >= floor
    ]
    kept.sort(key=lambda j: -state["scores"].get(j.key, {}).get("score", 0))
    print(f"  → {len(kept)} at or above {floor}")
    return {"shortlist": kept}


def _jd_text(job: Job) -> str:
    """Prefer the description the source already gave us; fetch the page only if it is thin."""
    if len(job.description) >= 600:
        return job.description
    try:
        _, text = jdmod.fetch_jd(job.url)
    except Exception:
        text = ""
    return text if len(text) > len(job.description) else job.description


def tailor_job(llm, conn, profile, job: Job, job_id: int, score: dict, min_ats: int) -> int | None:
    """Tailor the resume to one job and queue it. Returns the application id, or None if skipped."""
    text = _jd_text(job)
    if len(text) < 200:
        print(f"  ! {job.title[:44]}: no readable job description - skipped")
        return None
    try:
        jd = jdmod.analyze_jd(llm, text, job.title)
        out = Path("data/tailored") / hashlib.sha1(job.key.encode()).hexdigest()[:12]
        res = tailor(llm, Path(profile.resume_tex), jd, profile.skills + profile.skills_extra, out)
    except Exception as exc:
        print(f"  ! {job.title[:44]}: {exc}")
        return None

    if res.after.score < min_ats:
        print(f"  - {job.title[:44]} ({job.company}): ATS {res.after.score} < {min_ats} - not a real match, skipped")
        return None

    # A recruiter sees the filename. Give it your name, not "resume.pdf".
    pdf = out / (re.sub(r"[^A-Za-z0-9]+", "_", profile.full_name).strip("_") + "_Resume.pdf")
    shutil.copy(res.pdf_path, pdf)

    return db.create_application(
        conn, job_id,
        score=score.get("score", 0),
        reasons=score.get("reasons", ""),
        missing="; ".join(res.gaps),
        resume_variant="tailored",
        resume_pdf=str(pdf),
        ats_before=res.before.score,
        ats_after=res.after.score,
        added=", ".join(res.added),
        answers=json.dumps(profile.answers, ensure_ascii=False),
    )


def tailor_node(state: HuntState) -> dict:
    conn, llm, profile = state["conn"], state["llm"], state["profile"]
    job_ids, scores = state["job_ids"], state["scores"]
    todo = state["shortlist"][: state.get("max_tailor", 10)]
    skipped = len(state["shortlist"]) - len(todo)
    if skipped:
        print(f"  → tailoring the top {len(todo)} ({skipped} more above the floor; raise --max-tailor to do them)")
    queued: list[int] = []

    for index, job in enumerate(todo, 1):
        app_id = tailor_job(llm, conn, profile, job, job_ids[job.key], scores.get(job.key, {}), state.get("min_ats", 60))
        if app_id:
            queued.append(app_id)
            row = db.get_application(conn, app_id)
            print(f"  ✓ [{index}/{len(todo)}] {job.title[:44]} — {job.company}  ATS {row['ats_before']}→{row['ats_after']}")
        conn.commit()
    return {"queued": queued}


def build_graph():
    graph = StateGraph(HuntState)
    graph.add_node("hunt", hunt_node)
    graph.add_node("dedupe", dedupe_node)
    graph.add_node("score", score_node)
    graph.add_node("shortlist", shortlist_node)
    graph.add_node("tailor", tailor_node)

    graph.add_edge(START, "hunt")
    graph.add_edge("hunt", "dedupe")
    graph.add_edge("dedupe", "score")
    graph.add_edge("score", "shortlist")
    graph.add_edge("shortlist", "tailor")
    graph.add_edge("tailor", END)

    return graph.compile()


def run_hunt(llm, conn, profile, sources=None, min_score: int = 70,
             max_tailor: int = 10, min_ats: int = 60) -> list[int]:
    app = build_graph()
    result = app.invoke(
        {
            "llm": llm,
            "conn": conn,
            "profile": profile,
            "sources": sources,
            "min_score": min_score,
            "max_tailor": max_tailor,
            "min_ats": min_ats,
            "jobs": [],
            "job_ids": {},
            "scores": {},
            "shortlist": [],
            "queued": [],
        }
    )
    return result.get("queued", [])
