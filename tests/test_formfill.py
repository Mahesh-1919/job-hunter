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


def test_relocation_is_not_a_location_field():
    # regression: "location" used to match inside "relocation" and filled the city
    assert value_for("Are you open to relocation to Kuwait?") == "Not looking to relocate."
    assert value_for("Location (City)") == "Hyderabad, India"


def test_work_authorization_is_jurisdiction_gated():
    from job_hunter_agent.apply import _same_country
    from dataclasses import replace
    me = replace(PROFILE, country="India")
    assert _same_country(me, "Bengaluru, India")
    assert not _same_country(me, "Kuwait City, Kuwait")
    assert not _same_country(me, "")  # unknown location -> a human decides


def test_authorization_and_sponsorship_are_different_questions():
    assert match_field("Are you legally authorized to work in the country where the job is located?",
                       {"work_authorized": "Yes", "sponsorship": "No"})[0] == "work_authorized"
    assert match_field("Will you now or in the future require company sponsorship to retain or extend your work authorization?",
                       {"work_authorized": "Yes", "sponsorship": "No"})[0] == "sponsorship"


def test_choice_candidates_come_from_facts():
    from dataclasses import replace
    from job_hunter_agent.choices import choice_candidates
    me = replace(PROFILE, work={"visa_sponsorship_required": False, "relocation_ok": True})
    assert choice_candidates("sponsorship", me) == ["no"]
    assert choice_candidates("relocation", me) == ["yes"]
    assert choice_candidates("veteran", me)[0] == "not a veteran"


def test_sensitive_questions_never_reach_the_model():
    from job_hunter_agent.answers import askable
    assert askable("What is your core technical stack?")
    assert askable("Tell us about a project you are proud of")
    for q in ["Are you bound by a non-compete agreement?", "Do you require visa sponsorship?",
              "What are your salary expectations?", "Gender", "Do you have a security clearance?"]:
        assert not askable(q), q


def test_answerer_drops_unsure_and_invented_answers(monkeypatch):
    from job_hunter_agent import answers

    reply = {"answers": {
        "What is your core technical stack?": {"answer": "Python and FastAPI.", "confident": True},
        "Describe your biggest achievement": {"answer": "I cut costs by 93%.", "confident": True},
        "Do you speak Arabic?": {"answer": "Yes", "confident": False},
    }}
    monkeypatch.setattr(answers, "ask_json", lambda *a, **k: reply)
    fn = answers.make_answerer(object(), PROFILE, "Built APIs in FastAPI. Cut latency 25%.")
    got = fn(["What is your core technical stack?", "Describe your biggest achievement", "Do you speak Arabic?"])
    assert got == {"What is your core technical stack?": "Python and FastAPI."}


def test_application_urls():
    from job_hunter_agent.apply import application_url
    assert application_url("https://jobs.lever.co/acme/abc-123") == "https://jobs.lever.co/acme/abc-123/apply"
    assert application_url("https://jobs.lever.co/acme/abc-123/apply") == "https://jobs.lever.co/acme/abc-123/apply"
    assert application_url("https://jobs.ashbyhq.com/acme/uuid") == "https://jobs.ashbyhq.com/acme/uuid/application"
    assert application_url("https://boards.greenhouse.io/acme/jobs/1") == "https://boards.greenhouse.io/acme/jobs/1"


def test_placeholder_labels_are_not_questions():
    from job_hunter_agent.apply import _is_generic, _marked_required
    assert _is_generic("Type your response")
    assert _is_generic("Name")
    assert not _is_generic("What is your core technical stack?")
    assert _marked_required("Full name ✱")
    assert _marked_required("Why do you want to work at Palantir? *")
    assert not _marked_required("Portfolio URL")


def test_long_questions_do_not_match_plain_profile_fields():
    from job_hunter_agent.apply import match_field

    values = {"email": "a@b.c", "location": "Pune", "start_date": "Immediate", "phone": "1"}
    for label in (
        "Purely optional, do you have any questions for us? Email is fine.",
        "Please share with us the location that you plan to work from.",
        "Any other information on availability or start date you want to share?",
    ):
        assert match_field(label, values) is None
    assert match_field("Email*", values)[0] == "email"
