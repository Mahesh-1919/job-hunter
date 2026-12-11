from job_hunter_agent import db
from job_hunter_agent.models import Job


def _applied(conn, job):
    job_id = db.upsert_job(conn, job)
    app_id = db.create_application(conn, job_id)
    db.set_status(conn, app_id, "applied", "test")
    conn.commit()
    return app_id


def test_same_url_is_blocked(tmp_path):
    conn = db.connect(tmp_path / "d.db")
    a = Job("greenhouse", "1", "Backend Engineer", "Acme", "https://boards.greenhouse.io/acme/jobs/1?gh_src=x")
    app_id = _applied(conn, a)
    again = Job("manual", "other", "Backend Engineer", "", "https://boards.greenhouse.io/acme/jobs/1")
    assert f"#{app_id}" in db.already_applied(conn, again)


def test_same_role_at_same_company_is_blocked_across_sources(tmp_path):
    conn = db.connect(tmp_path / "d.db")
    _applied(conn, Job("greenhouse", "1", "Backend Engineer", "Acme", "https://a.test/1"))
    dup = Job("remotive", "99", "backend engineer", "ACME", "https://remotive.test/x")
    assert db.already_applied(conn, dup)


def test_unrelated_job_is_allowed(tmp_path):
    conn = db.connect(tmp_path / "d.db")
    _applied(conn, Job("greenhouse", "1", "Backend Engineer", "Acme", "https://a.test/1"))
    assert db.already_applied(conn, Job("greenhouse", "2", "Frontend Engineer", "Acme", "https://a.test/2")) is None
