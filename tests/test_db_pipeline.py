import sqlite3

from job_hunter_agent import db
from job_hunter_agent.models import Job


def test_old_database_is_migrated(tmp_path):
    path = tmp_path / "old.db"
    old = sqlite3.connect(path)
    old.executescript(
        """CREATE TABLE jobs (id INTEGER PRIMARY KEY, source TEXT, external_id TEXT, title TEXT,
             company TEXT, url TEXT, location TEXT DEFAULT '', remote INTEGER DEFAULT 0,
             salary TEXT DEFAULT '', ats TEXT DEFAULT '', description TEXT DEFAULT '',
             posted_at TEXT DEFAULT '', first_seen_at TEXT DEFAULT '', UNIQUE(source, external_id));
           CREATE TABLE applications (id INTEGER PRIMARY KEY, job_id INTEGER, status TEXT DEFAULT 'queued',
             score INTEGER DEFAULT 0, reasons TEXT DEFAULT '', missing TEXT DEFAULT '',
             resume_variant TEXT DEFAULT '', cover_letter TEXT DEFAULT '', answers TEXT DEFAULT '{}',
             needs_human INTEGER DEFAULT 0, error TEXT DEFAULT '', created_at TEXT DEFAULT '',
             submitted_at TEXT, UNIQUE(job_id));"""
    )
    old.commit()
    old.close()

    conn = db.connect(path)
    cols = {r["name"] for r in conn.execute("PRAGMA table_info(applications)")}
    assert {"resume_pdf", "ats_before", "ats_after", "added"} <= cols


def test_application_stores_tailoring_result(tmp_path):
    conn = db.connect(tmp_path / "t.db")
    job_id = db.upsert_job(conn, Job("s", "1", "Backend Engineer", "Acme", "https://x.test/1"))
    app_id = db.create_application(conn, job_id, resume_pdf="data/x.pdf", ats_before=80, ats_after=88, added="SQL")
    row = db.get_application(conn, app_id)
    assert (row["resume_pdf"], row["ats_before"], row["ats_after"], row["added"]) == ("data/x.pdf", 80, 88, "SQL")
    assert db.create_application(conn, job_id) is None  # same job is never queued twice
