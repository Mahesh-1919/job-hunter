"""The hunt pipeline.

    hunt -> dedupe -> score -> shortlist -> draft -> enqueue -> END

Deliberately ends at "enqueue". Submitting an application is a separate,
explicit command (`jobhunter approve`) - nothing in this graph can send anything.
"""

from __future__ import annotations

from langgraph.graph import END, START, StateGraph

from . import db, drafting, scoring
from .dedupe import normalize_url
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

        kept.append(job)
        seen_keys.add(job.key)
        seen_urls.add(url)
        # Upsert now, not after scoring, so anything already harvested is never
        # paid for with LLM tokens again - even if it scores below the floor.
        job_ids[job.key] = db.upsert_job(conn, job)

    conn.commit()
    if dropped_seen or dropped_avoid:
        print(f"  → {len(kept)} new ({dropped_seen} already seen, {dropped_avoid} avoided)")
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


def draft_node(state: HuntState) -> dict:
    conn, llm, profile = state["conn"], state["llm"], state["profile"]
    job_ids, scores = state["job_ids"], state["scores"]
    queued: list[int] = []

    for index, job in enumerate(state["shortlist"], 1):
        score = scores.get(job.key, {})
        best = score.get("best_resume") or (profile.resumes[0].name if profile.resumes else "")

        try:
            draft = drafting.draft_application(llm, profile, job, best)
        except Exception as exc:
            # No usable draft means no application. Never queue a blank form.
            print(f"  ! [{index}/{len(state['shortlist'])}] {job.title[:40]}: {exc}")
            continue

        app_id = db.create_application(
            conn,
            job_ids[job.key],
            score=score.get("score", 0),
            reasons=score.get("reasons", ""),
            missing="; ".join(score.get("missing", [])),
            resume_variant=draft["resume_variant"],
            cover_letter=draft["cover_letter"],
            answers=drafting.answers_json(draft["answers"]),
        )
        if app_id:
            queued.append(app_id)
            print(f"  ✓ [{index}/{len(state['shortlist'])}] {job.title[:52]} — {job.company}")

    conn.commit()
    return {"queued": queued}


def build_graph():
    graph = StateGraph(HuntState)
    graph.add_node("hunt", hunt_node)
    graph.add_node("dedupe", dedupe_node)
    graph.add_node("score", score_node)
    graph.add_node("shortlist", shortlist_node)
    graph.add_node("draft", draft_node)

    graph.add_edge(START, "hunt")
    graph.add_edge("hunt", "dedupe")
    graph.add_edge("dedupe", "score")
    graph.add_edge("score", "shortlist")
    graph.add_edge("shortlist", "draft")
    graph.add_edge("draft", END)

    return graph.compile()


def run_hunt(llm, conn, profile, sources=None, min_score: int = 70) -> list[int]:
    app = build_graph()
    result = app.invoke(
        {
            "llm": llm,
            "conn": conn,
            "profile": profile,
            "sources": sources,
            "min_score": min_score,
            "jobs": [],
            "job_ids": {},
            "scores": {},
            "shortlist": [],
            "queued": [],
        }
    )
    return result.get("queued", [])
