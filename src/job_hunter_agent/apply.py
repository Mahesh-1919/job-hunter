"""Fill and submit a real application form.

One generic filler instead of three per-ATS fillers: Greenhouse, Lever and Ashby
all render an ordinary HTML form, so walking the visible inputs and matching on
their label/name/placeholder covers all three, plus most native career pages.

The safety rule is enforced here, not in the prompt: any required field we cannot
match an answer to is reported as unfilled, and the application is marked
needs_human rather than submitted half-filled.
"""

from __future__ import annotations

import os
import re
import time
from pathlib import Path

from .answers import askable, make_answerer
from .choices import CHOICE_KEYS, JURISDICTION_KEYS, choice_candidates, range_option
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
    "years_experience": ["years of experience", "years of relevant", "years of professional",
                         "years of work", "how many years"],
    "country": ["what country are you located in", "country of residence", "country you reside",
                "which country do you"],
    "current_title": ["current or most recent job title", "current job title", "current title",
                      "most recent job title", "most recent title"],
    "current_company": ["current or most recent employer", "current employer", "current company",
                        "most recent employer", "most recent company"],
}

# Same idea, but for the answers drafted from profile.yaml.
ANSWER_KEYWORDS = {
    "tech_stack": ["core technical stack", "technical stack", "tech stack", "primary tech",
                   "technologies you"],
    "why_interested": ["why are you interested", "why do you want", "why this role",
                       "why this company", "why us", "interested in", "motivation",
                       "what interests you", "tell us why"],
    "source": ["how did you hear", "how you heard", "heard about", "hear about", "where did you find",
               "how did you find", "source"],
    "start_date": ["start date", "available to start", "when can you start",
                   "notice period", "availability"],
    "salary_expectation": ["salary", "compensation", "expected pay", "desired salary"],
    "sponsorship": ["require company sponsorship", "require sponsorship", "sponsorship", "visa"],
    "work_authorized": ["legally authorized", "legally authorised", "authorized to work",
                        "authorised to work", "eligible to work", "right to work"],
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

_REQ_MARK = re.compile(r"[*\u2731\u2217]|\(required\)|\brequired\b", re.I)
_GENERIC_LABEL = re.compile(
    r"^\s*(type|enter|write|add|your|please|select|choose|answer|response|text|input)\b.{0,30}$", re.I
)


def _marked_required(label: str) -> bool:
    return bool(_REQ_MARK.search(label or ""))


def _is_generic(label: str) -> bool:
    """Placeholder text ("Type your response") says nothing about the question."""
    return len(_clean(label).split()) < 3 or bool(_GENERIC_LABEL.match(_clean(label)))


_NEARBY_JS = """(el, arg) => {
  // Smallest ancestor that holds the whole control (for a group: every option) plus its question text.
  const total = arg.group ? document.querySelectorAll('input[name="' + arg.group + '"]').length : arg.max;
  let n = el;
  for (let i = 0; i < 7 && n.parentElement; i++) {
    n = n.parentElement;
    const t = (n.innerText || '').trim();
    const inputs = arg.group ? n.querySelectorAll('input[name="' + arg.group + '"]').length : n.querySelectorAll('input,textarea,select').length;
    const enough = arg.group ? inputs >= total : true;
    if (enough && t.length >= 6 && t.length < 900 && (arg.group || inputs <= arg.max) && (arg.optLen ? t.length > arg.optLen + 8 : true)) return t;
  }
  return '';
}"""


def _nearby(element, max_inputs: int = 1, group: str | None = None,
            option_labels: list[str] | None = None) -> tuple[str, str]:
    """(question, full surrounding text). The required marker often sits on another line."""
    opts = [o.strip() for o in (option_labels or []) if o.strip()]
    try:
        full = element.evaluate(
            _NEARBY_JS, {"max": max_inputs, "group": group, "optLen": sum(len(o) for o in opts)}
        ) or ""
    except Exception:
        return "", ""
    lines = [ln.strip() for ln in full.split("\n") if ln.strip()]
    # the question is the first line that is not itself one of the options
    candidates = [ln for ln in lines if _clean(ln) not in {_clean(o) for o in opts}]
    question = next((ln for ln in candidates if len(ln.split()) >= 3), candidates[0] if candidates else "")
    return question, full


_WS = re.compile(r"\s+")


def _clean(label: str) -> str:
    label = _WS.sub(" ", (label or "").lower())
    label = label.replace("*", "").replace("\u2731", "").replace(":", "")
    return re.sub(r"\s*\((required|optional)\)", "", label).strip()




def _same_country(profile: Profile, job_location: str) -> bool:
    country = (profile.country or "").lower()
    return bool(country) and country in (job_location or "").lower()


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
        "country": profile.country,
        "current_title": profile.current_title,
        "current_company": profile.current_company,
        "years_experience": str(profile.years_experience) if profile.years_experience else "",
    }
    for key, value in answers.items():
        values[key] = str(value or "").strip()
    for key in CHOICE_KEYS:  # dropdown questions are answered from facts, not from a sentence
        cands = choice_candidates(key, profile)
        if cands and not values.get(key):
            values[key] = cands[0].capitalize()
    return {k: v for k, v in values.items() if v and v.strip()}


_QUESTION_KEYS = {"work_authorized", "sponsorship", "years_experience", "tech_stack", "source",
                  "why_interested", "relocation", "salary_expectation"}


def match_field(label: str, values: dict[str, str]) -> tuple[str, str] | None:
    text = _clean(label)
    if not text:
        return None

    if text in _FULL_NAME_LABELS and values.get("full_name"):
        return ("full_name", values["full_name"])

    # A long sentence or a question mentions many words by accident ("...do you have any
    # questions? email me"). Only keys that are genuinely asked as questions may match it.
    is_question = len(text) > 70 or "?" in text or len(text.split()) > 8
    best: tuple[int, str, str] | None = None
    for key, keywords in {**FIELD_KEYWORDS, **ANSWER_KEYWORDS}.items():
        value = values.get(key)
        if not value:
            continue
        if is_question and key not in _QUESTION_KEYS:
            continue
        for keyword in keywords:
            if is_question and keyword == "interested in" and not text.startswith("why"):
                continue
            if re.search(rf"(?<![a-z]){re.escape(keyword)}", text) and (best is None or len(keyword) > best[0]):
                best = (len(keyword), key, value)

    return (best[1], best[2]) if best else None


def _label_for(page, element) -> str:
    value = element.get_attribute("aria-label")
    if value and value.strip():
        return value
    labelled = element.get_attribute("aria-labelledby")
    if labelled:
        try:
            node = page.query_selector(f"[id='{labelled.split()[0]}']")
            if node and node.inner_text().strip():
                return node.inner_text()
        except Exception:
            pass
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
    try:  # a label sitting in the same wrapper (Greenhouse's react-select fields)
        wrapper = element.query_selector(
            "xpath=ancestor::*[.//label][count(.//input | .//textarea | .//select) = 1][1]//label"
        )
        if wrapper and wrapper.inner_text().strip():
            return wrapper.inner_text()
    except Exception:
        pass
    for attr in ("placeholder", "title"):  # last resort: placeholders are examples, not questions
        value = element.get_attribute(attr)
        if value and value.strip():
            return value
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


def _pick_combobox(page, element, candidates: list[str]) -> bool:
    """Open a custom dropdown (react-select style) and click the matching visible option."""
    element.click()
    page.wait_for_timeout(500)
    options = page.locator("[role=option]:visible")
    texts = [_clean(options.nth(i).inner_text()) for i in range(options.count())]
    for cand in candidates:
        want = _clean(cand)
        for exact in (True, False):
            if not exact and len(want) <= 3:
                continue  # "no" must not match "not specified"
            for index, text in enumerate(texts):
                if (text == want) if exact else (want in text):
                    options.nth(index).click(timeout=3000)
                    page.wait_for_timeout(300)
                    return True
    page.keyboard.press("Escape")
    return False


def _stuck(element, value: str) -> bool:
    """Read the field back. A widget that silently discards input must not count as filled."""
    try:
        return bool((element.input_value() or "").strip())
    except Exception:
        return True  # not a text control we can read back; trust the fill


_OPTION_JS = "el => (el.closest('label')?.innerText || el.parentElement?.innerText || el.value || '').trim()"


def _fill_choice_groups(page, profile: Profile, values: dict, job_location: str, report: dict) -> None:
    """Radio and checkbox groups. Answer the ones backed by profile facts; report every other required one."""
    groups: dict[str, list] = {}
    for element in page.query_selector_all("input[type=radio], input[type=checkbox]"):
        try:
            if element.is_visible() or element.evaluate("el => !!el.closest('label') && el.closest('label').offsetParent !== null"):
                groups.setdefault(element.get_attribute("name") or f"_{id(element)}", []).append(element)
        except Exception:
            continue

    for name, members in groups.items():
        try:
            if any(m.is_checked() for m in members):
                continue
            option_labels = [m.evaluate(_OPTION_JS) for m in members]
            question, surrounding = _nearby(
                members[0], group=members[0].get_attribute("name") or None,
                max_inputs=len(members), option_labels=option_labels,
            )
            required = _marked_required(question) or _marked_required(surrounding) or any(
                m.get_attribute("required") is not None or m.get_attribute("aria-required") == "true" for m in members
            )
            kind = (members[0].get_attribute("type") or "radio").lower()
            match = match_field(question, values) if kind == "radio" else None

            if match and match[0] in CHOICE_KEYS:
                key = match[0]
                if key in JURISDICTION_KEYS and not _same_country(profile, job_location):
                    report["unfilled"].append(f"{question[:60]} (work authorization depends on the job's country)")
                    continue
                labels = [_clean(m.evaluate(_OPTION_JS)) for m in members]
                picked = False
                for cand in choice_candidates(key, profile):
                    want = _clean(cand)
                    for exact in (True, False):
                        for member, text in zip(members, labels):
                            if ((text == want) if exact else (len(want) > 3 and want in text)):
                                member.check(force=True)
                                picked = True
                                break
                        if picked:
                            break
                    if picked:
                        break
                if picked:
                    report["filled"].append(f"{key} ← {question[:40]}")
                    continue
            if required:
                report["unfilled"].append(f"{question[:70] or name} ({kind} - choose yourself)")
        except Exception as exc:
            report["unfilled"].append(f"{name} ({exc})")


def fill_form(page, profile: Profile, answers: dict[str, str], resume: Path | None,
              job_location: str = "", answerer=None) -> dict:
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

    pending: list[tuple[object, str, bool]] = []  # text fields nothing in the profile covers

    for element in page.query_selector_all("input, textarea, select"):
        label = ""
        try:
            if not element.is_visible():
                continue
            ftype = (element.get_attribute("type") or "").lower()
            if ftype in _SKIP_TYPES:
                continue

            label = _label_for(page, element)
            tag = element.evaluate("el => el.tagName.toLowerCase()")
            opts = [o.inner_text() for o in element.query_selector_all("option")] if tag == "select" else []
            surrounding = ""
            if _is_generic(label):
                question, surrounding = _nearby(element, option_labels=opts)
                label = question or label
            match = match_field(label, values)
            required = (
                element.get_attribute("required") is not None
                or element.get_attribute("aria-required") == "true"
                or _marked_required(label)
                or _marked_required(surrounding)
            )
            is_combo = element.get_attribute("role") == "combobox"

            if not match:
                if not required:
                    _, around = _nearby(element, option_labels=opts)
                    required = _marked_required(around)
                is_text = tag in ("textarea", "input") and not is_combo
                already = ""
                try:
                    already = (element.input_value() or "").strip()
                except Exception:
                    pass
                if already:
                    continue  # pre-filled by the site (e.g. phone country code)
                if is_text and label.strip() and askable(label) and not _is_generic(label):
                    pending.append((element, label.strip(), required))
                elif is_text and required:
                    report["unfilled"].append(f"{label.strip()[:60] or '(unlabelled)'} (could not read the question)")
                elif required:
                    report["unfilled"].append(label or "(unlabelled required field)")
                continue

            key, value = match
            if key in JURISDICTION_KEYS and not _same_country(profile, job_location):
                # Work authorization depends on where the JOB is. One stored answer is
                # only true for your own country, so anywhere else a human decides.
                report["unfilled"].append(f"{label[:60]} (work authorization depends on the job's country)")
                continue
            if key in CHOICE_KEYS and is_combo:
                if not _pick_combobox(page, element, choice_candidates(key, profile) + [value]):
                    report["unfilled"].append(f"{label[:60]} (no matching option for {key})")
                    continue
            elif tag == "select":
                picked = False
                if key == "years_experience":
                    index = range_option([_clean(t) for t in opts], profile.years_experience)
                    if index is not None:
                        element.select_option(index=index)
                        picked = True
                if not picked:
                    picked = any(_pick_option(element, c) for c in choice_candidates(key, profile) + [value])
                if not picked:
                    if required:
                        report["unfilled"].append(label)
                    continue
            else:
                element.fill(value)
                if element.get_attribute("role") == "combobox" or element.get_attribute("aria-autocomplete"):
                    # Autocomplete: the typed text is discarded unless a suggestion is chosen.
                    page.wait_for_timeout(1200)
                    options = page.locator("[role=option]:visible")
                    if options.count():
                        try:
                            options.first.click(timeout=3000)
                            page.wait_for_timeout(300)
                        except Exception:
                            pass
                if not _stuck(element, value):
                    report["unfilled"].append(f"{label[:60]} (typed it, but the page did not keep it)")
                    continue
            report["filled"].append(f"{key} ← {label[:40]}")
        except Exception as exc:
            report["unfilled"].append(f"{label or '?'} ({exc})")

    _fill_choice_groups(page, profile, values, job_location, report)

    if pending:
        counts: dict[str, int] = {}
        for _, lab, _ in pending:
            counts[lab] = counts.get(lab, 0) + 1
        # two fields with one label cannot be told apart, so a person answers those
        pending = [(e, l, r) for e, l, r in pending if counts[l] == 1 or report["unfilled"].append(f"{l[:60]} (appears twice)")]
        written = answerer([lab for _, lab, _ in pending]) if answerer else {}
        for element, lab, required in pending:
            text = written.get(lab)
            try:
                if text:
                    element.fill(text)
                    if _stuck(element, text):
                        report["filled"].append(f"answer ← {lab[:40]}")
                        report.setdefault("ai_answers", {})[lab] = text
                        continue
                if required:
                    report["unfilled"].append(f"{lab[:70]} (needs your answer)")
            except Exception as exc:
                report["unfilled"].append(f"{lab[:60]} ({exc})")

    if resume and resume.exists():
        page.wait_for_timeout(2500)
        try:
            report["resume_uploaded"] = resume.name in page.content()
        except Exception:
            report["resume_uploaded"] = False

    report["unfilled"] = list(dict.fromkeys(report["unfilled"]))  # same question can render twice
    return report


def application_url(url: str) -> str:
    """Lever and Ashby put the form on its own page; Greenhouse has it inline."""
    base = url.split("?")[0].rstrip("/")
    if "jobs.lever.co" in base and not base.endswith("/apply"):
        return base + "/apply"
    if "ashbyhq.com" in base and not base.endswith("/application"):
        return base + "/application"
    return url


_LINK = re.compile(r'href="([^"]+)"')
_ATS_HOSTS = ("greenhouse.io", "lever.co", "ashbyhq.com", "workable.com", "smartrecruiters.com",
              "jobs.", "careers.", "/careers", "/jobs")


def resolve_apply_url(job: Job) -> str | None:
    """Aggregator posts (HN comments) are not forms. Find the real link, or None."""
    if "news.ycombinator.com" not in job.url:
        return job.url
    import html as _html

    from .sources.http import get_json

    try:
        item = get_json(f"https://hn.algolia.com/api/v1/items/{job.external_id}")
    except Exception:
        return None
    links = [_html.unescape(u) for u in _LINK.findall(item.get("text") or "")]
    links = [u for u in links if u.startswith("http") and "linkedin.com" not in u]
    ranked = [u for u in links if any(h in u for h in _ATS_HOSTS)] or links
    return max(ranked, key=len) if ranked else None


_APPLY_BTN = re.compile(r"^\s*(apply|apply now|apply for this (job|role|position)|apply here)\s*$", re.I)
_FORM_HOSTS = ("greenhouse.io", "lever.co", "ashbyhq.com", "workable.com", "smartrecruiters.com")


def _field_count(page) -> int:
    n = 0
    for el in page.query_selector_all("input, textarea, select"):
        try:
            if el.is_visible() and (el.get_attribute("type") or "").lower() not in _SKIP_TYPES | {"search"}:
                n += 1
        except Exception:
            pass
    return n


def reach_form(page) -> bool:
    """Career pages often hide the form behind an Apply button or an embedded frame.
    Open it as its own page so the normal filler can work on it."""
    for _ in range(3):
        if _field_count(page) >= 3:
            return True
        for frame in page.frames[1:]:
            if any(h in frame.url for h in _FORM_HOSTS):
                page.goto(frame.url, wait_until="domcontentloaded", timeout=60000)
                page.wait_for_timeout(4000)
                break
        else:
            link = next((a.get_attribute("href") for a in page.query_selector_all("a[href]")
                         if any(h in (a.get_attribute("href") or "") for h in _FORM_HOSTS)), None)
            if link and link.startswith("http"):
                page.goto(application_url(link), wait_until="domcontentloaded", timeout=60000)
                page.wait_for_timeout(4000)
                continue
            btn = page.get_by_role("button", name=_APPLY_BTN)
            if btn.count() == 0:
                btn = page.get_by_role("link", name=_APPLY_BTN)
            if btn.count() == 0:
                return False
            try:
                btn.first.click(timeout=5000)
            except Exception:
                return False
            page.wait_for_timeout(4000)
    return _field_count(page) >= 3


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
    llm=None,
    allow_ai_answers: bool = False,
) -> dict:
    """Opens the posting in your persisted browser session, fills it, submits."""
    if answers and cover_letter:
        answers = {**answers, "cover_letter": cover_letter}

    answerer = None
    if llm is not None:
        from .latex_resume import plain_text

        tex = Path(profile.resume_tex)
        answerer = make_answerer(llm, profile, plain_text(tex.read_text()) if tex.exists() else "")

    shots = Path("data/screenshots")
    shots.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime("%Y%m%d-%H%M%S")

    target = resolve_apply_url(job)
    if not target:
        return {"filled": [], "unfilled": [], "resume_uploaded": False, "submitted": False,
                "screenshot": "", "note": "no apply link found in the post - apply by hand or email"}

    with browser_session(job.source) as context:
        page = context.pages[0] if context.pages else context.new_page()
        page.goto(application_url(target), wait_until="domcontentloaded", timeout=60000)
        page.wait_for_timeout(5000)

        if not reach_form(page):
            report = {"filled": [], "unfilled": [], "resume_uploaded": False, "submitted": False,
                      "note": "could not find an application form on the page - apply by hand"}
            safe = re.sub(r"[^A-Za-z0-9]+", "-", f"{job.source}-{job.external_id}").strip("-")[:60]
            report["screenshot"] = str(shots / f"{stamp}-{safe}.png")
            page.screenshot(path=report["screenshot"], full_page=True)
            return report

        report = fill_form(page, profile, answers, resume, job.location, answerer)
        report["submitted"] = False
        safe = re.sub(r"[^A-Za-z0-9]+", "-", f"{job.source}-{job.external_id}").strip("-")[:60]
        report["screenshot"] = str(shots / f"{stamp}-{safe}.png")
        page.screenshot(path=report["screenshot"], full_page=True)

        if dry_run:
            report["note"] = "dry run - nothing submitted"
            return report

        if os.getenv("JOBHUNTER_ALLOW_SUBMIT") != "1":
            report["note"] = "submitting is switched off - set JOBHUNTER_ALLOW_SUBMIT=1 in .env when you are ready"
            return report

        if report["unfilled"]:
            report["note"] = "required fields had no answer - not submitted"
            return report

        if report.get("ai_answers") and not allow_ai_answers:
            report["note"] = ("contains AI-written answers - read them above, then re-run with "
                              "--allow-ai-answers if they are accurate")
            return report

        if resume and not report["resume_uploaded"]:
            report["note"] = "could not confirm the tailored resume attached - not submitted"
            return report

        if not _submit(page):
            report["note"] = "no submit button found - not submitted"
            return report

        page.wait_for_timeout(4000)
        page.screenshot(path=report["screenshot"].replace(".png", "-after.png"), full_page=True)
        report["submitted"] = True
        return report
