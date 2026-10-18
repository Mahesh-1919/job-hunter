"""jobhunter - hunt jobs, draft applications, approve, track.

Nothing here submits an application except `approve`. The hunt pipeline is read-only.
"""

from __future__ import annotations

import argparse
import html
import json
import os
import re
import shutil
import sys
import time
from pathlib import Path

from . import apply as applicant
from . import db, drafting, graph
from .llm import make_llm
from .models import Job
from .profile import load_profile
from .sources.base import strip_html
from .sources.http import get_text

DEFAULT_DB = "data/jobhunter.db"

# Where each source's own site lives, so `login` can open the right page.
LOGIN_URLS = {
    "wellfound": "https://wellfound.com/login",
    "talent500": "https://www.talent500.co/login",
    "linkedin": "https://www.linkedin.com/login",
}


# --------------------------------------------------------------------- helpers


def _conn(args):
    return db.connect(args.db)


def _profile():
    return load_profile()


def _row_out(row, columns):
    return [str(row[c]) if row[c] is not None else "" for c in columns]


def _table(rows: list[list[str]], headers: list[str]) -> str:
    widths = [
        max(len(headers[i]), *(len(r[i]) for r in rows)) if rows else len(headers[i])
        for i in range(len(headers))
    ]
    line = "  ".join(h.ljust(widths[i]) for i, h in enumerate(headers))
    out = [line, "  ".join("-" * w for w in widths)]
    for r in rows:
        out.append("  ".join(r[i].ljust(widths[i]) for i in range(len(headers))))
    return "\n".join(out)


# ---------------------------------------------------------------------- commands


def cmd_init(args) -> int:
    example = Path("profile.example.yaml")
    target = Path("profile.yaml")
    if target.exists():
        print(f"{target} already exists - not overwriting")
    elif example.exists():
        shutil.copy(example, target)
        print(f"created {target} from the example - now fill it in")
    Path("resumes").mkdir(exist_ok=True)
    Path("data").mkdir(exist_ok=True)
    if not Path(".env").exists() and Path(".env.example").exists():
        shutil.copy(".env.example", ".env")
        print("created .env from .env.example - add your GROQ_API_KEY")
    print("\nnext:  1. edit profile.yaml   2. drop PDFs into resumes/   3. jobhunter hunt")
    return 0


def cmd_hunt(args) -> int:
    profile = _profile()
    llm = make_llm()
    conn = _conn(args)
    sources = [s.strip() for s in args.sources.split(",")] if args.sources else None
    floor = args.min_score if args.min_score is not None else int(os.getenv("MIN_SCORE", "70"))

    print(f"hunting (score floor {floor})")
    queued = graph.run_hunt(llm, conn, profile, sources=sources, min_score=floor)

    print(f"\n{len(queued)} application(s) drafted")
    if queued:
        print("review them with:  jobhunter queue")
    return 0


def cmd_queue(args) -> int:
    conn = _conn(args)
    rows = db.applications_by_status(conn, "queued")
    if not rows:
        print("queue is empty - run `jobhunter hunt`")
        return 0

    table = _table(
        [
            [
                str(r["id"]),
                str(r["score"]),
                _job(conn, r["job_id"])["company"],
                _job(conn, r["job_id"])["title"][:44],
                r["resume_variant"],
                "YES" if r["needs_human"] else "",
            ]
            for r in rows
        ],
        ["id", "score", "company", "title", "resume", "manual"],
    )
    print(table)
    print("\ninspect with `jobhunter show <id>`, submit with `jobhunter approve <id>`")
    return 0


def _job(conn, job_id: int) -> dict:
    row = db.get_job(conn, job_id)
    return dict(row) if row else {}


def cmd_show(args) -> int:
    conn = _conn(args)
    app = db.get_application(conn, args.id)
    if not app:
        print(f"no application {args.id}")
        return 1
    job = _job(conn, app["job_id"])
    answers = json.loads(app["answers"] or "{}")

    print(f"#{app['id']}  {job.get('title')} — {job.get('company')}")
    print(f"  url       {job.get('url')}")
    print(f"  source    {job.get('source')}  ats={job.get('ats') or 'native'}")
    print(f"  status    {app['status']}    score={app['score']}")
    print(f"  resume    {app['resume_variant']}")
    print(f"  why       {app['reasons']}")
    if app["missing"]:
        print(f"  gaps      {app['missing']}")
    print(f"\n--- cover letter ---\n{app['cover_letter']}\n")
    if answers:
        print("--- answers ---")
        for k, v in answers.items():
            print(f"  {k}: {v}")
    if args.history:
        print("\n--- history ---")
        for e in db.history(conn, args.id):
            print(f"  {e['at']}  {e['status']}  {e['note']}")
    return 0


def _resolve_targets(conn, token: str) -> list[int]:
    if token == "all":
        return [r["id"] for r in db.applications_by_status(conn, "queued")]
    return [int(t) for t in token.split(",")]


def cmd_approve(args) -> int:
    profile = _profile()
    conn = _conn(args)
    targets = _resolve_targets(conn, args.id)
    if not targets:
        print("nothing queued")
        return 0

    ok = failed = 0
    for index, app_id in enumerate(targets, 1):
        app = db.get_application(conn, app_id)
        if not app:
            print(f"  ! no application {app_id}")
            continue
        job = db.get_job(conn, app["job_id"])
        variant = profile.resume(app["resume_variant"])
        resume = variant.path if variant else None

        print(f"[{index}/{len(targets)}] {job['title'][:50]} — {job['company']}")
        try:
            report = applicant.apply_to_job(
                job,
                profile,
                json.loads(app["answers"] or "{}"),
                app["cover_letter"],
                resume,
                dry_run=args.dry_run,
            )
        except Exception as exc:
            db.set_error(conn, app_id, str(exc))
            conn.commit()
            print(f"  ! failed: {exc}")
            failed += 1
            continue

        for line in report["filled"]:
            print(f"    ✓ {line}")
        for line in report["unfilled"]:
            print(f"    ? {line}")
        print(f"    screenshot: {report['screenshot']}")

        if report.get("submitted"):
            db.set_status(conn, app_id, "applied", f"resume={app['resume_variant']}")
            ok += 1
            print("    → submitted")
        else:
            db.set_status(conn, app_id, "queued", report.get("note", "not submitted"))
            print(f"    → held back: {report.get('note')}")

        conn.commit()
        if index < len(targets):
            time.sleep(8)  # do not hammer a single employer

    print(f"\n{ok} submitted, {failed} failed, {len(targets) - ok - failed} held back")
    return 0 if failed == 0 else 1


def cmd_status(args) -> int:
    conn = _conn(args)

    if args.set:
        if ":" not in args.set:
            print("--set takes <app_id>:<status>, e.g. --set 12:interviewed")
            return 1
        app_id, status = args.set.split(":", 1)
        db.set_status(conn, int(app_id), status.strip(), "manual update")
        conn.commit()
        print(f"#{app_id} → {status}")

    print("\napplications by status:")
    print(_table([[r["status"], str(r["n"])] for r in db.stats(conn)], ["status", "count"]))

    if args.app:
        print(f"\nhistory for #{args.app}:")
        for e in db.history(conn, int(args.app)):
            print(f"  {e['at']}  {e['status']}  {e['note']}")
    return 0


def cmd_login(args) -> int:
    from .sources.browser_sources import browser_session

    url = LOGIN_URLS.get(args.source, f"https://{args.source}")
    print(f"opening {url} - log in, then close the window when done")
    with browser_session(args.source) as context:
        page = context.pages[0] if context.pages else context.new_page()
        page.goto(url, wait_until="domcontentloaded")
        context.wait_for_event("close", timeout=0)
    print(f"session saved for {args.source}")
    return 0


def cmd_apply(args) -> int:
    """Ad-hoc: paste a job URL you found yourself and get it drafted/queued."""
    text = get_text(args.url)
    raw = re.search(r"<title[^>]*>(.*?)</title>", text, re.S | re.I)
    page_title = html.unescape(re.sub(r"\s+", " ", raw.group(1))).strip() if raw else args.url
    title = re.split(r"\s+[-|–—]\s+", page_title)[0].strip() or args.url

    host = re.sub(r"^www\.", "", re.sub(r"://.*$", "", args.url))
    job = Job(
        source=f"manual-{host}",
        external_id=args.url,
        title=title,
        company="",
        url=args.url,
        description=strip_html(text)[:3000],
    )

    profile = _profile()
    conn = _conn(args)
    job_id = db.upsert_job(conn, job)

    print(f"scoring {title[:60]}...")
    from .scoring import score_jobs

    llm = make_llm()
    scores = score_jobs(llm, profile, [job])
    score = scores.get(job.key, {})

    best = score.get("best_resume") or (profile.resumes[0].name if profile.resumes else "")
    try:
        draft = drafting.draft_application(llm, profile, job, best)
    except ValueError as exc:
        print(f"could not draft: {exc}")
        return 1

    app_id = db.create_application(
        conn,
        job_id,
        score=score.get("score", 0),
        reasons=score.get("reasons", ""),
        missing="; ".join(score.get("missing", [])),
        resume_variant=draft["resume_variant"],
        cover_letter=draft["cover_letter"],
        answers=drafting.answers_json(draft["answers"]),
    )
    conn.commit()

    if not app_id:
        print("this job is already in the queue")
        return 0

    print(f"queued as #{app_id} (score {score.get('score', 0)}) - `jobhunter show {app_id}`")
    if args.now:
        args.id, args.dry_run = str(app_id), args.dry_run
        return cmd_approve(args)
    return 0


# ------------------------------------------------------------------------ parser


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="jobhunter",
        description="Hunt jobs, draft applications, approve them, track what you sent.",
    )
    parser.add_argument("--db", default=DEFAULT_DB, help=f"sqlite path (default {DEFAULT_DB})")

    # Accept --db after the subcommand too, which is how people actually type it.
    # SUPPRESS stops the subparser default from clobbering the top-level value.
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--db", default=argparse.SUPPRESS, help=f"sqlite path (default {DEFAULT_DB})")

    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("init", parents=[common],
                   help="create profile.yaml, resumes/ and .env from the examples").set_defaults(fn=cmd_init)

    p = sub.add_parser("hunt", parents=[common], help="run the pipeline and fill the review queue")
    p.add_argument("--sources", help="comma list, e.g. remotive,greenhouse - default: whatever profile.yaml enables")
    p.add_argument("--min-score", type=int, help="shortlist floor (default MIN_SCORE in .env, else 70)")
    p.set_defaults(fn=cmd_hunt)

    sub.add_parser("queue", parents=[common],
                   help="list drafted applications waiting for you").set_defaults(fn=cmd_queue)

    p = sub.add_parser("show", parents=[common], help="show one drafted application in full")
    p.add_argument("id", type=int)
    p.add_argument("--history", action="store_true")
    p.set_defaults(fn=cmd_show)

    p = sub.add_parser("approve", parents=[common], help="fill and submit real application forms")
    p.add_argument("id", help="application id, comma list, or `all`")
    p.add_argument("--dry-run", action="store_true", help="fill everything and screenshot, submit nothing")
    p.set_defaults(fn=cmd_approve)

    p = sub.add_parser("status", parents=[common], help="application tracking")
    p.add_argument("--set", help="<app_id>:<status>, e.g. --set 12:interviewed")
    p.add_argument("--app", type=int, help="show the event history for one application")
    p.set_defaults(fn=cmd_status)

    p = sub.add_parser("login", parents=[common],
                       help="open a browser so a login-walled source can be used")
    p.add_argument("source")
    p.set_defaults(fn=cmd_login)

    p = sub.add_parser("apply", parents=[common],
                       help="draft a single job from a URL you found yourself")
    p.add_argument("url")
    p.add_argument("--now", action="store_true", help="submit it immediately after drafting")
    p.add_argument("--dry-run", action="store_true")
    p.set_defaults(fn=cmd_apply)

    return parser


def main(argv: list[str] | None = None) -> None:
    args = build_parser().parse_args(argv)
    try:
        sys.exit(args.fn(args))
    except RuntimeError as exc:
        # Missing GROQ key, unreadable profile - a message, not a traceback.
        print(f"error: {exc}")
        sys.exit(1)
    except KeyboardInterrupt:
        print("\ninterrupted")
        sys.exit(130)


if __name__ == "__main__":
    main()
