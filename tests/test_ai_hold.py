from job_hunter_agent.jd import _ASHBY, _GREENHOUSE, _LEVER


def test_ats_url_patterns():
    m = _ASHBY.search("https://jobs.ashbyhq.com/ramp/34413f8d-26bf-4bbc-8ade-eb309a0e2245")
    assert m.group(1) == "ramp" and m.group(2) == "34413f8d-26bf-4bbc-8ade-eb309a0e2245"
    assert _GREENHOUSE.search("https://boards.greenhouse.io/stripe/jobs/6176758").group(2) == "6176758"
    assert _LEVER.search("https://jobs.lever.co/palantir/10dfc8bc-99ad-4ca2-ab76-853cb90a92c2")
