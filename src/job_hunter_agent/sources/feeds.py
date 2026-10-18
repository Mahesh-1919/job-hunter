"""Free, key-less JSON feeds. No login, no rate-limit surprises, no ban risk."""

from __future__ import annotations

from ..models import Job, Profile
from .base import Source, strip_html
from .http import get_json


class RemotiveSource(Source):
    name = "remotive"
    URL = "https://remotive.com/api/remote-jobs"

    def fetch(self, profile: Profile) -> list[Job]:
        query = profile.target_roles[0] if profile.target_roles else "software engineer"
        data = get_json(self.URL, search=query, limit=50)
        out = []
        for j in data.get("jobs", []):
            out.append(
                Job(
                    source=self.name,
                    external_id=str(j.get("id")),
                    title=(j.get("title") or "").strip(),
                    company=(j.get("company_name") or "").strip(),
                    url=j.get("url") or "",
                    location=j.get("candidate_required_location") or "",
                    remote=True,
                    salary=j.get("salary") or "",
                    description=strip_html(j.get("description") or ""),
                    posted_at=j.get("publication_date") or "",
                    tags=j.get("tags") or [],
                )
            )
        return out


class RemoteOKSource(Source):
    name = "remoteok"
    URL = "https://remoteok.com/api"
    # Their terms require linking back to the posting - we keep the url on every row.
    LEGAL_ATTRIBUTION = True

    def fetch(self, profile: Profile) -> list[Job]:
        data = get_json(self.URL)
        out = []
        for j in data:
            if not isinstance(j, dict) or not j.get("position"):
                continue  # index 0 is their legal notice, not a job
            lo, hi = j.get("salary_min") or 0, j.get("salary_max") or 0
            salary = f"{lo:,} - {hi:,}" if lo and hi else ""
            out.append(
                Job(
                    source=self.name,
                    external_id=str(j.get("id")),
                    title=(j.get("position") or "").strip(),
                    company=(j.get("company") or "").strip(),
                    url=j.get("url") or "",
                    location=j.get("location") or "",
                    remote=True,
                    salary=salary,
                    description=strip_html(j.get("description") or ""),
                    posted_at=j.get("date") or "",
                    tags=j.get("tags") or [],
                )
            )
        return out


class ArbeitnowSource(Source):
    name = "arbeitnow"
    URL = "https://www.arbeitnow.com/api/job-board-api"
    MAX_PAGES = 3  # they rate-limit; three pages is plenty per run

    def fetch(self, profile: Profile) -> list[Job]:
        url, out, pages = self.URL, [], 0
        while url and pages < self.MAX_PAGES:
            data = get_json(url)
            pages += 1
            for j in data.get("data", []):
                out.append(
                    Job(
                        source=self.name,
                        external_id=j.get("slug") or "",
                        title=(j.get("title") or "").strip(),
                        company=(j.get("company_name") or "").strip(),
                        url=j.get("url") or "",
                        location=j.get("location") or "",
                        remote=bool(j.get("remote")),
                        description=strip_html(j.get("description") or ""),
                        posted_at=j.get("created_at") or "",
                        tags=j.get("tags") or [],
                    )
                )
            url = (data.get("links") or {}).get("next")
        return [j for j in out if j.external_id]


class JobicySource(Source):
    name = "jobicy"
    URL = "https://jobicy.com/api/v2/remote-jobs"

    def fetch(self, profile: Profile) -> list[Job]:
        data = get_json(self.URL, count=50)
        out = []
        for j in data.get("jobs", []):
            lo, hi = j.get("annualSalaryMin"), j.get("annualSalaryMax")
            currency = j.get("salaryCurrency") or "USD"
            salary = f"{currency} {lo:,} - {hi:,}" if lo and hi else ""
            out.append(
                Job(
                    source=self.name,
                    external_id=str(j.get("id")),
                    title=(j.get("jobTitle") or "").strip(),
                    company=(j.get("companyName") or "").strip(),
                    url=j.get("url") or "",
                    location=j.get("jobGeo") or "",
                    remote=True,
                    salary=salary,
                    description=strip_html(j.get("jobDescription") or ""),
                    posted_at=j.get("pubDate") or "",
                    tags=[j.get("jobLevel") or "", j.get("jobType") or ""],
                )
            )
        return out


class HackerNewsSource(Source):
    """The monthly "Ask HN: Who is hiring?" thread, via Algolia's free HN API.

    Comment tags do not inherit the thread's `author_whoishiring` tag, so the
    thread is resolved first and then read whole - 266 postings in one request.
    """

    name = "hackernews"
    STORIES = "https://hn.algolia.com/api/v1/search_by_date"
    ITEM = "https://hn.algolia.com/api/v1/items/{id}"

    def fetch(self, profile: Profile) -> list[Job]:
        stories = get_json(
            self.STORIES, tags="story,author_whoishiring", hitsPerPage=10
        ).get("hits", [])
        thread = next(
            (s for s in stories if "who is hiring" in (s.get("title") or "").lower()),
            None,
        )
        if not thread:
            print("  ! hackernews: no 'Who is hiring' thread found")
            return []

        children = get_json(self.ITEM.format(id=thread["objectID"])).get("children") or []
        wanted = [w.lower() for w in profile.target_roles + profile.skills]

        out: list[Job] = []
        for child in children:
            text = strip_html(child.get("text") or "")
            if len(text) < 60 or not any(w in text.lower() for w in wanted):
                continue

            parts = [p.strip() for p in text.split("|")]
            head = parts[0]
            out.append(
                Job(
                    source=self.name,
                    external_id=str(child.get("id")),
                    title=(parts[1] if len(parts) > 1 else head)[:120],
                    company=head[:80],
                    url=f"https://news.ycombinator.com/item?id={child.get('id')}",
                    location=(parts[2] if len(parts) > 2 else "")[:80],
                    remote="remote" in text.lower(),
                    description=text[:1500],
                    posted_at=thread.get("created_at") or "",
                )
            )
        return out

