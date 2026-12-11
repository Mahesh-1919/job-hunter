"""LLM construction and tolerant JSON extraction."""

from __future__ import annotations

import json
import os
import re
import time
from collections import deque

from dotenv import load_dotenv
from langchain_core.messages import HumanMessage, SystemMessage
from langchain_groq import ChatGroq

load_dotenv()


def _groq(model: str):
    key = os.getenv("GROQ_API_KEY") or os.getenv("API_KEY")
    if not key:
        raise RuntimeError("GROQ_API_KEY is missing (free key: https://console.groq.com/keys)")
    return ChatGroq(
        model=model,
        api_key=key,
        temperature=0,
        max_retries=4,  # free tier answers 429 under load; the client backs off and retries
    )


def make_llm():
    """Groq free tier. Rate limits are per model, so a second model absorbs the overflow."""
    primary = _groq(os.getenv("GROQ_MODEL", "openai/gpt-oss-120b"))
    backup_name = os.getenv("GROQ_FALLBACK_MODEL", "llama-3.3-70b-versatile")
    if backup_name:
        return primary.with_fallbacks([_groq(backup_name)])
    return primary


_FENCE = re.compile(r"```(?:json)?\s*(.*?)```", re.DOTALL)


def parse_json_loose(text: str):
    """Pull a JSON object out of an LLM reply that may wrap it in prose or fences.

    Scans character by character so braces inside strings do not end the object early.
    """
    t = (text or "").strip()
    m = _FENCE.search(t)
    if m:
        t = m.group(1).strip()

    try:
        return json.loads(t)
    except json.JSONDecodeError:
        pass

    start = t.find("{")
    if start == -1:
        raise ValueError(f"no JSON object in reply: {text[:200]!r}")

    depth, in_str, escape = 0, False, False
    for i in range(start, len(t)):
        c = t[i]
        if in_str:
            if escape:
                escape = False
            elif c == "\\":
                escape = True
            elif c == '"':
                in_str = False
            continue
        if c == '"':
            in_str = True
        elif c == "{":
            depth += 1
        elif c == "}":
            depth -= 1
            if depth == 0:
                return json.loads(t[start : i + 1])
    raise ValueError(f"unterminated JSON object in reply: {text[:200]!r}")


# Groq's free tier caps tokens per minute (8,000 for gpt-oss-120b) and counts every
# request in the window, so a burst gets rejected outright. Spend the budget evenly.
_TPM = int(os.getenv("GROQ_TPM", "6500"))
_window: deque[tuple[float, int]] = deque()


def _throttle(tokens: int) -> None:
    while True:
        now = time.monotonic()
        while _window and now - _window[0][0] > 60:
            _window.popleft()
        if sum(t for _, t in _window) + tokens <= _TPM or not _window:
            _window.append((now, tokens))
            return
        wait = 60 - (now - _window[0][0]) + 0.5
        print(f"  … waiting {wait:.0f}s for Groq's per-minute token budget", flush=True)
        time.sleep(max(wait, 1))


def ask_json(llm, system: str, user: str):
    _throttle(int((len(system) + len(user)) / 3.5) + 900)  # +900 for the reply
    reply = llm.invoke([SystemMessage(content=system), HumanMessage(content=user)])
    return parse_json_loose(reply.content if hasattr(reply.content, "strip") else str(reply.content))
