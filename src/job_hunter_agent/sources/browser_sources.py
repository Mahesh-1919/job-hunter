"""Browser helper plus the YC scraper (client-rendered, no login)."""

from __future__ import annotations

import re
from contextlib import contextmanager
from pathlib import Path

from ..models import Job, Profile
from .base import Source

_BROWSERS = Path("data/browser")


@contextmanager
def browser_session(source: str, headless: bool = False):
    """Persistent context so a one-off `jobhunter login <source>` sticks."""
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        raise RuntimeError("playwright is not installed - run: uv sync && uv run playwright install chromium")

    store = _BROWSERS / source
    store.mkdir(parents=True, exist_ok=True)

    with sync_playwright() as p:
        context = p.chromium.launch_persistent_context(
            str(store),
            headless=headless,
            viewport={"width": 1440, "height": 900},
            args=["--disable-blink-features=AutomationControlled"],
        )
        try:
            yield context
        finally:
            context.close()


class YCSource(Source):
    """YC Work-at-a-Startup. No official API, and the index has no server-rendered
    postings and no JSON payload - the cards only exist after client-side render,
    so this reads the DOM. No login required. Public index shows a limited set;
    individual postings are reachable via `jobhunter apply <url>`.

    The card URL carries everything needed:
        /companies/<company-slug>/jobs/<id>-<title-slug>
    """

    name = "yc"
    fragile = True  # client-side DOM, so it moves when YC restyles
    BASE = "https://www.ycombinator.com"
    # YC's own role slugs; the index alone returns very few postings.
    PATHS = ["/jobs/role/all", "/jobs/role/software-engineer", "/jobs/role/product-manager"]
    CARD = re.compile(r"^/companies/([^/]+)/jobs/(.+)$")

    def fetch(self, profile: Profile) -> list[Job]:
        found: dict[str, Job] = {}
        with browser_session(self.name, headless=True) as context:
            page = context.pages[0] if context.pages else context.new_page()
            for path in self.PATHS:
                page.goto(self.BASE + path, wait_until="domcontentloaded", timeout=60000)
                page.wait_for_timeout(5000)
                page.mouse.wheel(0, 3000)
                page.wait_for_timeout(3000)

                for href, text in page.eval_on_selector_all(
                    "a",
                    "els => els.map(e => [e.getAttribute('href') || '', e.innerText || ''])",
                ):
                    m = self.CARD.match(href or "")
                    if not m:
                        continue
                    title = re.sub(r"\s+", " ", text).strip()
                    if not title:
                        # anchor text is empty; recover the title from the slug
                        title = m.group(2).split("-", 1)[-1].replace("-", " ").title()
                    found[m.group(0)] = Job(
                        source=self.name,
                        external_id=m.group(0),
                        title=title[:120],
                        company=m.group(1).replace("-", " ").title()[:80],
                        url=self.BASE + m.group(0),
                    )
        return list(found.values())
