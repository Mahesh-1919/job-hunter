from job_hunter_agent.dedupe import job_identity, normalize_url


def test_strips_tracking_params():
    a = normalize_url("https://Example.com/jobs/123/?utm_source=x&gclid=abc")
    b = normalize_url("https://example.com/jobs/123")
    assert a == b


def test_keeps_meaningful_query_params():
    assert "?page=2" in normalize_url("https://example.com/jobs?page=2&utm_source=a")


def test_drops_fragment_and_trailing_slash():
    assert normalize_url("https://a.com/x/#top") == normalize_url("https://a.com/x/")


def test_identity_ignores_case_and_punctuation():
    assert job_identity("Sr. Backend Engineer!", "Acme, Inc.") == job_identity(
        "sr backend engineer", "ACME Inc"
    )
    assert job_identity("Backend Engineer", "Acme") != job_identity("Frontend Engineer", "Acme")
