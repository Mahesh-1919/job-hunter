"""Pure identity/normalisation helpers, kept dependency-free so they are testable."""

from __future__ import annotations

import re
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

_TRACKING = {
    "utm_source", "utm_medium", "utm_campaign", "utm_term", "utm_content",
    "gclid", "fbclid", "ref", "ref_src", "source", "mc_cid", "mc_eid",
    "gh_src", "lever-source", "lever-origin", "src", "utm_id",
}

_SLUG_NOISE = re.compile(r"[^a-z0-9]+")


def normalize_url(url: str) -> str:
    """Strip the bits that make the same job look like two different ones."""
    parts = urlsplit(url.strip())
    query = urlencode(
        [(k, v) for k, v in parse_qsl(parts.query) if k.lower() not in _TRACKING]
    )
    path = parts.path.rstrip("/") or "/"
    return urlunsplit((parts.scheme.lower(), parts.netloc.lower(), path, query, ""))


def job_identity(title: str, company: str) -> str:
    """Fallback dedupe key when a source gives no stable id."""
    return f"{_SLUG_NOISE.sub('', title.lower())}|{_SLUG_NOISE.sub('', company.lower())}"
