"""Shared plumbing every source adapter leans on."""

from __future__ import annotations

import html
import re
from pathlib import Path

import yaml

from ..models import Job, Profile

_TAG = re.compile(r"<(script|style|noscript)[^>]*>.*?</\1>", re.I | re.S)
_ANY = re.compile(r"<[^>]+>")
_SPACE = re.compile(r"\s+")


def strip_html(text: str) -> str:
    text = _TAG.sub(" ", text or "")
    text = _ANY.sub(" ", text)
    return _SPACE.sub(" ", html.unescape(text)).strip()


class Source:
    """One adapter per job source. Must not raise on a bad response - return []."""

    name = ""
    fragile = False  # True for login-walled scrapers that break without warning

    def fetch(self, profile: Profile) -> list[Job]:  # pragma: no cover - interface
        raise NotImplementedError


def load_companies(ats: str, path: str = "companies.yaml") -> list[str]:
    file = Path(path)
    if not file.exists():
        return []
    return list((yaml.safe_load(file.read_text()) or {}).get(ats) or [])
