from job_hunter_agent.ats import contains, normalize, score_resume

RESUME = """
Mahesh Jyothula  mahesh@example.com  +91 98765 43210
Skills
Python, FastAPI, PostgreSQL, Docker, REST APIs, JavaScript, React, AWS, Kubernetes
Experience
Backend Software Engineer - built REST APIs in FastAPI backed by Postgres, deployed with Docker on AWS.
Led CI/CD pipeline work and wrote unit tests. Designed microservices handling high traffic services
for payments and notifications, improving latency and reliability across the platform for customers.
Education
B.Tech Computer Science, Hyderabad
""" * 2


def test_whole_token_match():
    assert not contains(normalize("a good developer"), "go")
    assert not contains(normalize("java developer"), "javascript")
    assert contains(normalize("wrote golang services"), "go")


def test_aliases_and_plurals():
    assert contains(normalize("deployed on k8s"), "kubernetes")
    assert contains(normalize("built postgres schemas"), "PostgreSQL")
    assert contains(normalize("designed apis"), "api")


def test_score_reports_hits_and_gaps():
    r = score_resume(RESUME, ["Python", "FastAPI", "Terraform", "Go"], ["React", "Rust"], "Backend Software Engineer")
    assert "Terraform" in r.required_missing and "Go" in r.required_missing
    assert "Python" in r.required_hit
    assert r.preferred_hit == ["React"]
    assert r.title_score == 1.0
    assert not r.format_issues


def test_adding_missing_keywords_raises_score():
    before = score_resume(RESUME, ["Python", "Terraform", "Kafka"])
    after = score_resume(RESUME + "\nTerraform Kafka", ["Python", "Terraform", "Kafka"])
    assert after.score > before.score


def test_unparseable_resume_is_flagged():
    r = score_resume("hi", ["Python"])
    assert r.format_issues


def test_concepts_are_supported_by_real_skills():
    from job_hunter_agent.ats import supported_by
    skills = ["postgresql", "mongodb", "aws", "node.js"]
    assert supported_by("Relational databases", skills)
    assert supported_by("NoSQL databases", skills)
    assert supported_by("Cloud deployments", skills)
    assert not supported_by("Kubernetes", skills)
    assert not supported_by("LLMs", skills)


def test_concepts_do_not_leak_into_unrelated_terms():
    from job_hunter_agent.ats import supported_by
    skills = ["rest apis", "postgresql", "aws", "node.js", "docker", "react"]
    # the real regression: "LLM APIs" contains the word "api" but is not something you declared
    assert not supported_by("LLM APIs", skills)
    assert not supported_by("GraphQL APIs", skills)
    assert not supported_by("Cloud security", skills)
    assert not supported_by("Container orchestration", skills)
    assert supported_by("Relational databases", skills)
    assert supported_by("Cloud deployments", skills)
    assert supported_by("SQL/Relational databases", skills)
