"""SQLite persistence. Three tables, no ORM, no migrations."""

from __future__ import annotations

import sqlite3
from pathlib import Path

from .dedupe import normalize_url
from .models import Job

SCHEMA = """
CREATE TABLE IF NOT EXISTS jobs (
    id            INTEGER PRIMARY KEY,
    source        TEXT NOT NULL,
    external_id   TEXT NOT NULL,
    title         TEXT NOT NULL,
    company       TEXT NOT NULL,
    url           TEXT NOT NULL,
    location      TEXT NOT NULL DEFAULT '',
    remote        INTEGER NOT NULL DEFAULT 0,
    salary        TEXT NOT NULL DEFAULT '',
    ats           TEXT NOT NULL DEFAULT '',
    description   TEXT NOT NULL DEFAULT '',
    posted_at     TEXT NOT NULL DEFAULT '',
    first_seen_at TEXT NOT NULL DEFAULT (datetime('now')),
    UNIQUE (source, external_id)
);

CREATE TABLE IF NOT EXISTS applications (
    id              INTEGER PRIMARY KEY,
    job_id          INTEGER NOT NULL REFERENCES jobs(id),
    status          TEXT NOT NULL DEFAULT 'queued',
    score           INTEGER NOT NULL DEFAULT 0,
    reasons         TEXT NOT NULL DEFAULT '',
    missing         TEXT NOT NULL DEFAULT '',
    resume_variant  TEXT NOT NULL DEFAULT '',
    cover_letter    TEXT NOT NULL DEFAULT '',
    answers         TEXT NOT NULL DEFAULT '{}',
    needs_human     INTEGER NOT NULL DEFAULT 0,
    error           TEXT NOT NULL DEFAULT '',
    created_at      TEXT NOT NULL DEFAULT (datetime('now')),
    submitted_at    TEXT,
    resume_pdf      TEXT NOT NULL DEFAULT '',
    ats_before      INTEGER NOT NULL DEFAULT 0,
    ats_after       INTEGER NOT NULL DEFAULT 0,
    added           TEXT NOT NULL DEFAULT '',
    UNIQUE (job_id)
);

CREATE TABLE IF NOT EXISTS events (
    id             INTEGER PRIMARY KEY,
    application_id INTEGER NOT NULL REFERENCES applications(id),
    status         TEXT NOT NULL,
    note           TEXT NOT NULL DEFAULT '',
    at             TEXT NOT NULL DEFAULT (datetime('now'))
);
"""


def connect(path: str | Path = "data/jobhunter.db") -> sqlite3.Connection:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    conn.executescript(SCHEMA)
    _migrate(conn)
    return conn


_NEW_COLUMNS = {
    "resume_pdf": "TEXT NOT NULL DEFAULT ''",
    "ats_before": "INTEGER NOT NULL DEFAULT 0",
    "ats_after": "INTEGER NOT NULL DEFAULT 0",
    "added": "TEXT NOT NULL DEFAULT ''",
}


def _migrate(conn: sqlite3.Connection) -> None:
    """Add columns introduced after a database was first created."""
    have = {r["name"] for r in conn.execute("PRAGMA table_info(applications)")}
    for name, ddl in _NEW_COLUMNS.items():
        if name not in have:
            conn.execute(f"ALTER TABLE applications ADD COLUMN {name} {ddl}")
    conn.commit()


# --------------------------------------------------------------------------- jobs


def upsert_job(conn: sqlite3.Connection, job: Job) -> int:
    conn.execute(
        """INSERT INTO jobs
             (source, external_id, title, company, url, location, remote,
              salary, ats, description, posted_at)
           VALUES (?,?,?,?,?,?,?,?,?,?,?)
           ON CONFLICT (source, external_id) DO UPDATE SET
             title=excluded.title, company=excluded.company, url=excluded.url,
             location=excluded.location, remote=excluded.remote,
             salary=excluded.salary, ats=excluded.ats,
             description=excluded.description, posted_at=excluded.posted_at""",
        (
            job.source, job.external_id, job.title, job.company, job.url,
            job.location, int(job.remote), job.salary, job.ats,
            job.description, job.posted_at,
        ),
    )
    row = conn.execute(
        "SELECT id FROM jobs WHERE source=? AND external_id=?",
        (job.source, job.external_id),
    ).fetchone()
    return int(row["id"])


def get_job(conn: sqlite3.Connection, job_id: int) -> Job | None:
    row = conn.execute("SELECT * FROM jobs WHERE id=?", (job_id,)).fetchone()
    if row is None:
        return None
    return Job(
        source=row["source"], external_id=row["external_id"], title=row["title"],
        company=row["company"], url=row["url"], location=row["location"],
        remote=bool(row["remote"]), salary=row["salary"], ats=row["ats"],
        description=row["description"], posted_at=row["posted_at"],
    )


def seen_keys(conn: sqlite3.Connection) -> set[str]:
    return {f"{r['source']}:{r['external_id']}" for r in conn.execute("SELECT source, external_id FROM jobs")}


def seen_urls(conn: sqlite3.Connection) -> set[str]:
    return {normalize_url(r["url"]) for r in conn.execute("SELECT url FROM jobs")}


# ----------------------------------------------------------------- applications


def create_application(
    conn: sqlite3.Connection, job_id: int, *, score: int = 0, reasons: str = "",
    missing: str = "", resume_variant: str = "", cover_letter: str = "",
    answers: str = "{}", needs_human: bool = False,
    resume_pdf: str = "", ats_before: int = 0, ats_after: int = 0, added: str = "",
) -> int | None:
    """Returns the new id, or None if this job is already in the queue."""
    try:
        cur = conn.execute(
            """INSERT INTO applications
                 (job_id, score, reasons, missing, resume_variant, cover_letter,
                  answers, needs_human, resume_pdf, ats_before, ats_after, added)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""",
            (job_id, score, reasons, missing, resume_variant, cover_letter,
             answers, int(needs_human), resume_pdf, ats_before, ats_after, added),
        )
    except sqlite3.IntegrityError:
        return None
    add_event(conn, int(cur.lastrowid), "queued", "tailored by hunter")
    return int(cur.lastrowid)


def already_applied(conn: sqlite3.Connection, job: Job) -> str | None:
    """Reason this job must not be submitted again, or None. Employers blacklist repeat applicants."""
    url = normalize_url(job.url)
    rows = conn.execute(
        """SELECT a.id, j.url, j.company, j.title FROM applications a JOIN jobs j ON j.id = a.job_id
           WHERE a.status = 'applied' OR a.submitted_at IS NOT NULL"""
    )
    for r in rows:
        if normalize_url(r["url"]) == url:
            return f"already applied to this posting (application #{r['id']})"
        if job.company and r["company"].lower() == job.company.lower() and r["title"].lower() == job.title.lower():
            return f"already applied to this role at {job.company} (application #{r['id']})"
    return None


def get_application(conn: sqlite3.Connection, app_id: int) -> sqlite3.Row | None:
    return conn.execute("SELECT * FROM applications WHERE id=?", (app_id,)).fetchone()


def applications_by_status(conn: sqlite3.Connection, status: str | None = None) -> list[sqlite3.Row]:
    if status:
        q = "SELECT * FROM applications WHERE status=? ORDER BY score DESC, id"
        return list(conn.execute(q, (status,)))
    return list(conn.execute("SELECT * FROM applications ORDER BY score DESC, id"))


def set_status(conn: sqlite3.Connection, app_id: int, status: str, note: str = "") -> None:
    if status == "applied":
        conn.execute(
            "UPDATE applications SET status=?, submitted_at=datetime('now'), error='' WHERE id=?",
            (status, app_id),
        )
    else:
        conn.execute("UPDATE applications SET status=? WHERE id=?", (status, app_id))
    add_event(conn, app_id, status, note)


def set_error(conn: sqlite3.Connection, app_id: int, error: str) -> None:
    conn.execute("UPDATE applications SET status='failed', error=? WHERE id=?", (error, app_id))
    add_event(conn, app_id, "failed", error)


def add_event(conn: sqlite3.Connection, app_id: int, status: str, note: str = "") -> None:
    conn.execute(
        "INSERT INTO events (application_id, status, note) VALUES (?,?,?)",
        (app_id, status, note),
    )


def history(conn: sqlite3.Connection, app_id: int) -> list[sqlite3.Row]:
    return list(conn.execute("SELECT * FROM events WHERE application_id=? ORDER BY id", (app_id,)))


def stats(conn: sqlite3.Connection) -> list[sqlite3.Row]:
    return list(
        conn.execute(
            "SELECT status, COUNT(*) AS n FROM applications GROUP BY status ORDER BY n DESC"
        )
    )
