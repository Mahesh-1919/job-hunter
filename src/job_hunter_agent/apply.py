"""Fill and submit a real application form.

One generic filler instead of three per-ATS fillers: Greenhouse, Lever and Ashby
all render an ordinary HTML form, so walking the visible inputs and matching on
their label/name/placeholder covers all three, plus most native career pages.

The safety rule is enforced here, not in the prompt: any required field we cannot
match an answer to is reported as unfilled, and the application is marked
needs_human rather than submitted half-filled.
"""

from __future__ import annotations

import re
import time
from pathlib import Path

from .models import Job, Profile
from .sources.browser_sources import browser_session

_SKIP_TYPES = {"hidden", "submit", "button", "image", "checkbox", "radio", "file", "range", "color"}

# Form label keyword -> canonical field. Longest keyword match wins, so
# "work email" beats the bare "email" rule.
FIELD_KEYWORDS = {
    "first_name": ["first name", "firstname", "given name", "fname"],
    "last_name": ["last name", "lastname", "family name", "surname", "lname"],
    "email": ["email address", "email", "e-mail"],
    "phone": ["phone number", "phone", "mobile", "telephone", "contact number"],
    "linkedin": ["linkedin url", "linkedin profile", "linkedin"],
    "github": ["github url", "github profile", "github"],
    "portfolio": ["portfolio", "personal website", "website url", "website", "url"],
    "location": ["current location", "city", "location", "where are you based"],
    "cover_letter": ["cover letter", "anything else", "additional information",
                     "anything you'd like", "message", "notes"],
    "years_experience": ["years of experience", "years of relevant", "experience"],
}

# Same idea, but for the answers drafted from profile.yaml.
ANSWER_KEYWORDS = {
    "why_interested": ["why are you interested", "why do you want", "why this role",
                       "why this company", "why us", "interested in", "motivation",
                       "what interests you", "tell us why"],
    "source": ["how did you hear", "where did you find", "how did you find", "source"],
    "start_date": ["start date", "available to start", "when can you start",
                   "notice period", "availability"],
    "salary_expectation": ["salary", "compensation", "expected pay", "desired salary"],
    "sponsorship": ["sponsorship", "visa", "work author", "legally authorized",
                    "legally authorised", "right to work"],
    "relocation": ["relocat"],
    "gender": ["gender"],
    "ethnicity": ["ethnic"],
    "veteran": ["veteran"],
    "disability": ["disab"],
    "referral": ["referral", "referred by"],
}

# The bare word "name" is only trusted when the whole label IS the applicant's
# name. Substring-matching it fills "Employee referral name", "Emergency contact
# name" and "Company name" with your own name, which is a wrong value in a real
# application - so this rule is an exact set, not a keyword.
_FULL_NAME_LABELS = {
    "name", "your name", "full name", "your full name",
    "name of applicant", "applicant name", "candidate name",
}

_WS = re.compile(r"\s+")


def _clean(label: str) -> str:
    label = _WS.sub(" ", (label or "").lower())
    label = label.replace("*", "").replace(":", "")
    return re.sub(r"\s*\((required|optional)\)", "", label).strip()


def build_values(profile: Profile, answers: dict[str, str]) -> dict[str, str]:
    """Every value the form is allowed to be filled with. Nothing else exists."""
    links = profile.links or {}
    values = {
        "first_name": profile.first_name,
        "last_name": profile.last_name,
        "full_name": profile.full_name,
        "email": profile.email,
        "phone": profile.phone,
        "location": profile.location,
        "linkedin": links.get("linkedin", ""),
        "github": links.get("github", ""),
        "portfolio": links.get("portfolio", ""),
    }
    for key, value in answers.items():
        values[key] = str(value or "").strip()
    return {k: v for k, v in values.items() if v and v.strip()}


def match_field(label: str, values: dict[str, str]) -> tuple[str, str] | None:
    text = _clean(label)
    if not text:
        return None

    if text in _FULL_NAME_LABELS and values.get("full_name"):
        return ("full_name", values["full_name"])

    best: tuple[int, str, str] | None = None
    for key, keywords in {**FIELD_KEYWORDS, **ANSWER_KEYWORDS}.items():
        value = values.get(key)
        if not value:
            continue
        for keyword in keywords:
            if keyword in text and (best is None or len(keyword) > best[0]):
                best = (len(keyword), key, value)

    return (best[1], best[2]) if best else None


def _label_for(page, element) -> str:
    for attr in ("aria-label", "placeholder", "title"):
        value = element.get_attribute(attr)
        if value and value.strip():
            return value
    try:
        parent = element.query_selector("xpath=ancestor::label[1]")
        if parent:
            return parent.inner_text()
    except Exception:
        pass
    ident = element.get_attribute("id")
    if ident:
        try:
            label = page.query_selector(f'label[for="{ident}"]')
            if label:
                return label.inner_text()
        except Exception:
            pass
    return element.get_attribute("name") or element.get_attribute("id") or ""


def _pick_option(element, value: str) -> bool:
    """Match the drafted answer to a real <option>.

    select_option() fires the change event; assigning .selected directly does not,
    and a form that never sees the change silently submits the default.
    """
    want = _clean(value)
    if not want:
        return False

    options = element.query_selector_all("option")
    texts = [_clean(o.inner_text()) for o in options]

    for exact in (True, False):
        for index, text in enumerate(texts):
            if (text == want) if exact else (want in text):
                attr = options[index].get_attribute("value")
                element.select_option(value=attr) if attr else element.select_option(index=index)
                return True
    return False


def fill_form(page, profile: Profile, answers: dict[str, str], resume: Path | None) -> dict:
    values = build_values(profile, answers)
    report = {"filled": [], "unfilled": [], "resume_uploaded": False}

    if resume and resume.exists():
        for upload in page.query_selector_all("input[type=file]"):
            try:
                upload.set_input_files(str(resume))
                report["resume_uploaded"] = True
                break
            except Exception:
                continue

    for element in page.query_selector_all("input, textarea, select"):
        try:
            if not element.is_visible():
                continue
            ftype = (element.get_attribute("type") or "").lower()
            if ftype in _SKIP_TYPES:
                continue

            label = _label_for(page, element)
            match = match_field(label, values)
            required = element.get_attribute("required") is not None

            if not match:
                if required:
                    report["unfilled"].append(label or "(unlabelled required field)")
                continue

            key, value = match
            if element.evaluate("el => el.tagName.toLowerCase()") == "select":
                if not _pick_option(element, value):
                    if required:
                        report["unfilled"].append(label)
                    continue
            else:
                element.fill(value)
            report["filled"].append(f"{key} ← {label[:40]}")
        except Exception as exc:
            report["unfilled"].append(f"{label or '?'} ({exc})")

    return report


_SUBMIT = re.compile(r"^(submit|submit application|apply|apply now|send|send application)$", re.I)


def _submit(page) -> bool:
    buttons = page.get_by_role("button", name=_SUBMIT)
    if buttons.count() == 0:
        buttons = page.get_by_role("link", name=_SUBMIT)
    if buttons.count() == 0:
        return False
    buttons.first.click()
    return True


def apply_to_job(
    job: Job,
    profile: Profile,
    answers: dict[str, str],
    cover_letter: str,
    resume: Path | None,
    *,
    dry_run: bool = False,
) -> dict:
    """Opens the posting in your persisted browser session, fills it, submits."""
    if answers and cover_letter:
        answers = {**answers, "cover_letter": cover_letter}

    shots = Path("data/screenshots")
    shots.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime("%Y%m%d-%H%M%S")

    with browser_session(job.source) as context:
        page = context.pages[0] if context.pages else context.new_page()
        page.goto(job.url, wait_until="domcontentloaded", timeout=60000)
        page.wait_for_timeout(5000)

        report = fill_form(page, profile, answers, resume)
        report["submitted"] = False
        report["screenshot"] = str(shots / f"{stamp}-{job.source}-{job.external_id[:24]}.png")
        page.screenshot(path=report["screenshot"], full_page=True)

        if dry_run:
            report["note"] = "dry run - nothing submitted"
            return report

        if report["unfilled"]:
            report["note"] = "required fields had no answer - not submitted"
            return report

        if not _submit(page):
            report["note"] = "no submit button found - not submitted"
            return report

        page.wait_for_timeout(4000)
        page.screenshot(path=report["screenshot"].replace(".png", "-after.png"), full_page=True)
        report["submitted"] = True
        return report
