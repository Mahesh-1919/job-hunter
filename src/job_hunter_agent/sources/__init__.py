"""Every source the hunter knows about, in the order they are run."""

from __future__ import annotations

from .ats import AshbySource, GreenhouseSource, LeverSource
from .base import Source
from .browser_sources import Talent500Source, WellfoundSource, YCSource
from .feeds import (
    ArbeitnowSource,
    HackerNewsSource,
    JobicySource,
    RemotiveSource,
    RemoteOKSource,
)

ALL: list[Source] = [
    RemotiveSource(),
    RemoteOKSource(),
    ArbeitnowSource(),
    JobicySource(),
    HackerNewsSource(),
    YCSource(),
    GreenhouseSource(),
    LeverSource(),
    AshbySource(),
    WellfoundSource(),
    Talent500Source(),
]


def resolve(names: list[str] | None = None, enabled: dict[str, bool] | None = None) -> list[Source]:
    """Pick sources: explicit --sources wins, otherwise whatever profile.yaml enables.

    Falls back to DEFAULT_SOURCES, not True - a profile that omits a key must not
    silently switch the fragile, ban-risk scrapers on.
    """
    from ..profile import DEFAULT_SOURCES

    by_name = {s.name: s for s in ALL}
    if names:
        unknown = [n for n in names if n not in by_name]
        if unknown:
            raise SystemExit(f"unknown source(s): {', '.join(unknown)}\navailable: {', '.join(by_name)}")
        return [by_name[n] for n in names]

    enabled = enabled or {}
    return [
        s for s in ALL
        if enabled.get(s.name, DEFAULT_SOURCES.get(s.name, True))
    ]
