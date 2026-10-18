"""LLM construction and tolerant JSON extraction."""

from __future__ import annotations

import json
import os
import re

from dotenv import load_dotenv
from langchain_core.messages import HumanMessage, SystemMessage
from langchain_groq import ChatGroq

load_dotenv()


def make_llm():
    api_key = os.getenv("GROQ_API_KEY") or os.getenv("API_KEY")
    if not api_key:
        raise RuntimeError("GROQ_API_KEY is missing (see .env.example)")
    return ChatGroq(
        model=os.getenv("GROQ_MODEL", "openai/gpt-oss-120b"),
        api_key=api_key,
        temperature=0,
    )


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


def ask_json(llm, system: str, user: str):
    reply = llm.invoke([SystemMessage(content=system), HumanMessage(content=user)])
    return parse_json_loose(reply.content if hasattr(reply.content, "strip") else str(reply.content))
