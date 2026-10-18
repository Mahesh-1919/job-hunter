"""The form filler is the one place a wrong match means a wrong value in a real
application, so its label matching is pinned down here."""

from pathlib import Path

from job_hunter_agent.apply import build_values, match_field
from job_hunter_agent.models import Profile, ResumeVariant

PROFILE = Profile(
    first_name="Mahesh",
    last_name="Jyothula",
    email="me@example.com",
    phone="+91 00000 00000",
    location="Hyderabad, India",
    links={
        "linkedin": "https://linkedin.com/in/mahesh",
        "github": "https://github.com/mahesh",
        "portfolio": "https://mahesh.dev",
    },
    summary="Backend and AI engineer.",
    years_experience=4,
    target_roles=["Backend Engineer"],
    skills=["python", "fastapi"],
    avoid=["internship"],
    work={"remote_ok": True},
    answers={
        "why_interested": "I want to own outcomes.",
        "source": "Found it myself.",
        "start_date": "30 days.",
        "salary_expectation": "USD 60-90k.",
        "sponsorship": "No visa sponsorship required.",
        "relocation": "Not looking to relocate.",
        "gender": "Male",
    },
    resumes=[ResumeVariant(name="backend", path=Path("resumes/backend.pdf"))],
    sources={},
)


def value_for(label: str) -> str | None:
    match = match_field(label, build_values(PROFILE, PROFILE.answers))
    return match[1] if match else None


def test_identity_fields():
    assert value_for("First Name") == "Mahesh"
    assert value_for("Last Name *") == "Jyothula"
    assert value_for("Email address (required)") == "me@example.com"
    assert value_for("Phone") == "+91 00000 00000"


def test_links_prefer_the_specific_rule_over_bare_url():
    assert value_for("LinkedIn Profile URL") == "https://linkedin.com/in/mahesh"
    assert value_for("GitHub") == "https://github.com/mahesh"


def test_company_name_is_not_filled_with_your_name():
    """The bare 'name' rule must not fire on a field about the employer."""
    assert value_for("Current Company Name") is None


def test_common_application_questions():
    assert value_for("Why do you want to work here?") == "I want to own outcomes."
    assert value_for("Do you require visa sponsorship?") == "No visa sponsorship required."
    assert value_for("Salary Expectation") == "USD 60-90k."
    assert value_for("How did you hear about this job?") == "Found it myself."
    assert value_for("Will you relocate?") == "Not looking to relocate."


def test_unknown_label_returns_none_so_it_gets_reported():
    assert value_for("Describe your greatest failure") is None


def test_unanswered_question_is_not_matched():
    """An empty answer must fall through to 'unfilled', never fill blank text."""
    values = build_values(PROFILE, {**PROFILE.answers, "referral": "  "})
    assert "referral" not in values
    assert match_field("Employee referral name", values) is None
