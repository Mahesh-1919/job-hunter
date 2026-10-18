"""ATS-direct sources: Greenhouse, Lever, Ashby.

These are the highest-quality sources here, and the only ones where the
application form is a known stable shape - so they are where `approve` is
reliable. Companies come from companies.yaml.
"""

from __future__ import annotations

from ..models import Job, Profile
from .base import Source, load_companies, strip_html
from .http import get_json


class GreenhouseSource(Source):
    name = "greenhouse"
    URL = "https://boards-api.greenhouse.io/v1/boards/{token}/jobs"

    def fetch(self, profile: Profile) -> list[Job]:
        out: list[Job] = []
        for token in load_companies("greenhouse"):
            try:
                data = get_json(self.URL.format(token=token), content=True)
            except Exception as exc:
                # One stale slug must not throw away the other employers.
                print(f"  ! greenhouse/{token}: {type(exc).__name__}")
                continue
            for j in data.get("jobs", []):
                out.append(
                    Job(
                        source=self.name,
                        external_id=f"{token}-{j.get('id')}",
                        title=(j.get("title") or "").strip(),
                        company=token,
                        url=j.get("absolute_url") or "",
                        location=(j.get("location") or {}).get("name", ""),
                        remote="remote" in ((j.get("location") or {}).get("name", "") or "").lower(),
                        ats="greenhouse",
                        description=strip_html(j.get("content") or ""),
                        posted_at=j.get("updated_at") or "",
                    )
                )
        return out


class LeverSource(Source):
    name = "lever"
    URL = "https://api.lever.co/v0/postings/{company}"

    def fetch(self, profile: Profile) -> list[Job]:
        out: list[Job] = []
        for company in load_companies("lever"):
            try:
                data = get_json(self.URL.format(company=company), mode="json")
            except Exception as exc:
                print(f"  ! lever/{company}: {type(exc).__name__}")
                continue
            for j in data if isinstance(data, list) else []:
                cat = j.get("categories") or {}
                sr = j.get("salaryRange") or {}
                salary = ""
                if sr.get("min") and sr.get("max"):
                    salary = f"{sr.get('currency', 'USD')} {sr['min']:,} - {sr['max']:,}"
                out.append(
                    Job(
                        source=self.name,
                        external_id=str(j.get("id") or ""),
                        title=(j.get("text") or "").strip(),
                        company=company,
                        url=j.get("hostedUrl") or "",
                        location=cat.get("location", ""),
                        remote="remote" in (cat.get("location", "") or "").lower(),
                        salary=salary,
                        ats="lever",
                        description=j.get("descriptionPlain") or "",
                        posted_at=str(j.get("createdAt") or ""),
                        tags=j.get("tags") or [],
                    )
                )
        return [j for j in out if j.external_id]


class AshbySource(Source):
    name = "ashby"
    URL = "https://api.ashbyhq.com/posting-api/job-board/{company}"

    def fetch(self, profile: Profile) -> list[Job]:
        out: list[Job] = []
        for company in load_companies("ashby"):
            try:
                data = get_json(
                    self.URL.format(company=company), includeCompensation=True
                )
            except Exception as exc:
                print(f"  ! ashby/{company}: {type(exc).__name__}")
                continue
            for j in data.get("jobs", []):
                comp = (j.get("compensation") or {}).get("compensationTierSummary") or ""
                out.append(
                    Job(
                        source=self.name,
                        external_id=str(j.get("id") or ""),
                        title=(j.get("title") or "").strip(),
                        company=company,
                        url=j.get("jobUrl") or j.get("applyUrl") or "",
                        location=j.get("location") or "",
                        remote=bool(j.get("isRemote")),
                        salary=comp,
                        ats="ashby",
                        description=strip_html(j.get("descriptionHtml") or j.get("descriptionPlain") or ""),
                        posted_at=j.get("publishedAt") or "",
                    )
                )
        return [j for j in out if j.external_id]
