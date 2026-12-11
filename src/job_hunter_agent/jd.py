"""Get the full job description and turn it into ATS keywords.

The hunt only keeps a 1,500-character snippet. Tailoring needs the whole posting,
so this fetches it again (ATS APIs where there is one, plain HTML otherwise).
Analysis results are cached by content hash: the same JD never costs two LLM calls,
which matters on Groq's free tier.
"""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import asdict, dataclass, field
from pathlib import Path

from .llm import ask_json
from .prompts import JD_SYSTEM
from .sources.base import strip_html
from .sources.http import get_json, get_text

CACHE = Path("data/jd_cache")
MAX_CHARS = 7000  # enough for any real JD; keeps the prompt cheap

_GREENHOUSE = re.compile(r"greenhouse\.io/(?:embed/job_app\?for=)?([^/?#]+)/jobs/(\d+)")
_ASHBY = re.compile(r"ashbyhq\.com/([^/?#]+)/([0-9a-f-]{36})")
_LEVER = re.compile(r"jobs\.lever\.co/([^/?#]+)/([0-9a-f-]{36})")


@dataclass
class JobDescription:
    title: str
    text: str
    required: list[str] = field(default_factory=list)
    preferred: list[str] = field(default_factory=list)


def fetch_jd(url: str) -> tuple[str, str]:
    """Returns (title, text). Text is empty if the page is client-rendered."""
    if m := _GREENHOUSE.search(url):
        data = get_json(f"https://boards-api.greenhouse.io/v1/boards/{m.group(1)}/jobs/{m.group(2)}")
        import html

        return data.get("title", ""), strip_html(html.unescape(data.get("content", "")))
    if m := _LEVER.search(url):
        data = get_json(f"https://api.lever.co/v0/postings/{m.group(1)}/{m.group(2)}")
        parts = [data.get("descriptionPlain", "")]
        for block in data.get("lists", []):
            parts.append(block.get("text", "") + " " + strip_html(block.get("content", "")))
        parts.append(data.get("additionalPlain", ""))
        return data.get("text", ""), " ".join(p for p in parts if p)

    if m := _ASHBY.search(url):
        # The posting page is client-rendered; the public board API carries the full text.
        board = get_json(f"https://api.ashbyhq.com/posting-api/job-board/{m.group(1)}")
        for job in board.get("jobs", []):
            if job.get("id") == m.group(2) or m.group(2) in (job.get("jobUrl") or ""):
                return job.get("title", ""), job.get("descriptionPlain") or strip_html(job.get("descriptionHtml", ""))

    page = get_text(url)
    raw = re.search(r"<title[^>]*>(.*?)</title>", page, re.S | re.I)
    title = re.split(r"\s+[-|–—]\s+", strip_html(raw.group(1)))[0] if raw else ""
    return title, strip_html(page)


def _clean_terms(items) -> list[str]:
    out, seen = [], set()
    for item in items or []:
        term = str(item).strip()
        if 1 < len(term) <= 40 and len(term.split()) <= 3 and term.lower() not in seen:
            seen.add(term.lower())
            out.append(term)
    return out


def analyze_jd(llm, text: str, title: str = "") -> JobDescription:
    text = text[:MAX_CHARS]
    CACHE.mkdir(parents=True, exist_ok=True)
    cache = CACHE / (hashlib.sha256(text.encode()).hexdigest()[:20] + ".json")
    if cache.exists():
        return JobDescription(**json.loads(cache.read_text()))

    data = ask_json(llm, JD_SYSTEM, f"JOB TITLE: {title}\n\nJOB DESCRIPTION\n{text}")
    required = _clean_terms(data.get("required"))
    preferred = [t for t in _clean_terms(data.get("preferred")) if t.lower() not in {r.lower() for r in required}]
    if not required and not preferred:
        raise ValueError("could not extract any requirements from this job description")

    jd = JobDescription(
        title=str(data.get("title") or title).strip(),
        text=text,
        required=required,
        preferred=preferred,
    )
    cache.write_text(json.dumps(asdict(jd), ensure_ascii=False))
    return jd
