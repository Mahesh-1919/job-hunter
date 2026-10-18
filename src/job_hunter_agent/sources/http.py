"""Thin httpx client so every source has the same timeout and polite User-Agent."""

from __future__ import annotations

import httpx

_client = httpx.Client(
    timeout=30,
    follow_redirects=True,
    headers={"User-Agent": "job-hunter-agent/0.1 (personal job search, contact: maheshjyothula23@gmail.com)"},
)


def get_json(url: str, **params):
    response = _client.get(url, params=params or None)
    response.raise_for_status()
    return response.json()


def get_text(url: str, **params) -> str:
    response = _client.get(url, params=params or None)
    response.raise_for_status()
    return response.text
