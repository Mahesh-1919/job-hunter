from job_hunter_agent.relevance import worth_scoring

ROLES = ["Software Engineer", "SDE", "Full Stack Developer", "Backend Developer"]


def drop(title, years=2):
    return worth_scoring(title, ROLES, years)


def test_keeps_target_roles():
    assert drop("Software Engineer II, Backend") is None
    assert drop("Full Stack Developer") is None
    assert drop("SDE 1") is None
    assert drop("Backend Engineer, Payments") is None
    assert drop("Product Engineer") is None


def test_drops_senior_roles_for_two_years_experience():
    assert drop("Senior Software Engineer") == "senior"
    assert drop("Staff Backend Engineer") == "senior"
    assert drop("Engineering Manager, Platform") == "senior"
    assert worth_scoring("Senior Software Engineer", ROLES, 6) is None


def test_drops_unrelated_and_interns():
    assert drop("Account Executive") == "off-role"
    assert drop("Technical Support Engineer") == "off-role"
    assert drop("Software Engineering Intern") == "intern"
