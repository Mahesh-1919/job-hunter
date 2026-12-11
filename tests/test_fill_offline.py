"""End-to-end checks of the form filler against a local copy of a Lever-style form.
No network, no real site, nothing is ever submitted."""

from dataclasses import replace
from pathlib import Path

import pytest

from job_hunter_agent.apply import fill_form
from test_formfill import PROFILE

playwright = pytest.importorskip("playwright.sync_api")
HTML = (Path(__file__).parent / "fixtures" / "lever_like.html").read_text()
ME = replace(PROFILE, years_experience=2, country="India",
             work={"visa_sponsorship_required": False, "relocation_ok": False})


@pytest.fixture(scope="module")
def page():
    with playwright.sync_playwright() as p:
        try:
            browser = p.chromium.launch(headless=True)
        except Exception as exc:  # chromium not installed
            pytest.skip(f"no browser: {exc}")
        yield browser.new_page()
        browser.close()


def fill(page, location):
    page.set_content(HTML)
    return fill_form(page, ME, {"source": "my own search"}, None, location, answerer=None)


def test_real_label_beats_placeholder(page):
    report = fill(page, "London, United Kingdom")
    assert page.input_value("#e") == "me@example.com"      # label, not "hello@example.com..."
    assert page.input_value("#n") == "Mahesh Jyothula"
    assert any(f.startswith("email") for f in report["filled"])


def test_dropdowns_use_facts(page):
    fill(page, "London, United Kingdom")
    years = page.eval_on_selector("select[name='cards[1][field0]']", "e => e.options[e.selectedIndex].text")
    heard = page.eval_on_selector("select[name='cards[2][field0]']", "e => e.options[e.selectedIndex].text")
    assert years == "1-3 years"            # 2 years of experience
    assert heard == "Job board"            # your own search, not "LinkedIn"


def test_work_authorization_left_alone_abroad(page):
    report = fill(page, "London, United Kingdom")
    assert not page.is_checked("input[name=auth][value=y]") and not page.is_checked("input[name=auth][value=n]")
    assert not page.is_checked("input[name=spons][value=y]") and not page.is_checked("input[name=spons][value=n]")
    assert any("work authorization" in u for u in report["unfilled"])


def test_work_authorization_answered_at_home(page):
    fill(page, "Bengaluru, India")
    assert page.is_checked("input[name=auth][value=y]")
    assert page.is_checked("input[name=spons][value=n]")


def test_required_free_text_is_reported_not_silently_skipped(page):
    report = fill(page, "London, United Kingdom")
    assert any("Describe your experience" in u for u in report["unfilled"])


def test_placeholder_only_optional_field_is_left_empty(page):
    fill(page, "London, United Kingdom")
    assert page.input_value("input[name='cards[4][field0]']") == ""
