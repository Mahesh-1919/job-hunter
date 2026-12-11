"""Deterministic ATS-style resume scoring.

No LLM here on purpose: the score must be repeatable, so a before/after
comparison actually means something. It is run on the text extracted from the
compiled PDF, which is what a real ATS parser sees.

    score = 65% required-keyword coverage
          + 15% preferred-keyword coverage
          + 10% job-title alignment
          + 10% parseability (headings, contact info, extractable text)
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

# Different spellings of one thing. Every variant maps to the first entry.
_ALIASES = [
    ["javascript", "js", "ecmascript", "es6"],
    ["typescript", "ts"],
    ["node.js", "nodejs", "node"],
    ["react", "react.js", "reactjs"],
    ["next.js", "nextjs"],
    ["nest.js", "nestjs"],
    ["express.js", "express", "expressjs"],
    ["fastapi", "fast api"],
    ["vue", "vue.js", "vuejs"],
    ["postgresql", "postgres", "psql"],
    ["mongodb", "mongo"],
    ["kubernetes", "k8s"],
    ["amazon web services", "aws"],
    ["google cloud", "gcp", "google cloud platform"],
    ["ci/cd", "cicd", "ci cd", "continuous integration"],
    ["rest", "restful", "rest api", "rest apis"],
    ["golang", "go"],
    ["machine learning", "ml"],
    ["large language model", "llm", "llms"],
    ["microservices", "microservice"],
]
_CANON: dict[str, str] = {}
for _group in _ALIASES:
    for _name in _group:
        _CANON[_name] = _group[0]

_HEADINGS = {
    "experience": ["experience", "work experience", "employment"],
    "education": ["education"],
    "skills": ["skills", "technical skills"],
    "projects": ["projects"],
}

_EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")
_PHONE = re.compile(r"(\+?\d[\d\s().-]{8,}\d)")
_NON_WORD = re.compile(r"[^a-z0-9+#./ ]+")


def normalize(text: str) -> str:
    return re.sub(r"\s+", " ", _NON_WORD.sub(" ", (text or "").lower())).strip()


def canonical(term: str) -> str:
    t = normalize(term)
    return _CANON.get(t, t)


# Generic phrases a JD uses for things you may well have under a specific name.
# Scoring stays literal (an ATS searches for the words), but the tailor may truthfully
# use the phrase when one of these real skills backs it up.
_CONCEPTS = {
    "relational database": ["postgresql", "postgres", "sql", "mysql", "sqlite", "oracle"],
    "nosql": ["mongodb", "redis", "dynamodb", "cassandra", "clickhouse"],
    "cloud": ["aws", "gcp", "azure", "amazon web services", "google cloud"],
    "message queue": ["sqs", "kafka", "rabbitmq", "redis"],
    "container": ["docker", "kubernetes"],
    "frontend": ["react", "next.js", "html", "css", "react native"],
    "backend": ["node.js", "nestjs", "express", "fastapi"],
    "api": ["rest", "restful", "graphql"],
}


_FILLER = {"database", "deployment", "platform", "service", "technology", "infrastructure",
           "development", "system", "tool", "experience", "environment", "computing", "storage"}


def _words(text: str) -> list[str]:
    """Lower-cased words with plurals folded, so "databases" == "database"."""
    out = []
    for w in re.split(r"[\s/,&-]+", normalize(text)):
        if w:
            out.append(w[:-1] if len(w) > 3 and w.endswith("s") and not w.endswith("ss") else w)
    return out


def _is_concept(term: str, concept: str) -> bool:
    """True only when the term IS the concept ("Cloud deployments"), not merely mentions its word
    ("LLM APIs" contains "api" but is not the API concept)."""
    t, c = _words(term), _words(concept)
    return bool(c) and t[: len(c)] == c and all(w in _FILLER for w in t[len(c):])


def supported_by(term: str, vocabulary: list[str]) -> bool:
    """Is this JD term something the candidate genuinely has, literally or by concept?"""
    vocab = [normalize(v) for v in vocabulary]
    if any(contains(v, term) for v in vocab):
        return True
    parts = [p for p in re.split(r"\s*/\s*", term) if p] or [term]  # "SQL/Relational databases"
    for concept, members in _CONCEPTS.items():
        if any(_is_concept(p, concept) for p in parts) and any(contains(v, m) for v in vocab for m in members):
            return True
    return False


def _variants(term: str) -> list[str]:
    """All spellings that count as a hit for this term."""
    canon = canonical(term)
    names = {canon, normalize(term)}
    for group in _ALIASES:
        if canon in group:
            names.update(group)
    # naive plural/singular so "api" matches "apis"
    names.update({n + "s" for n in list(names)} | {n[:-1] for n in list(names) if n.endswith("s")})
    return sorted((n for n in names if n), key=len, reverse=True)


def contains(haystack: str, term: str) -> bool:
    """Whole-token match, so 'go' does not hit 'good' and 'java' does not hit 'javascript'."""
    for name in _variants(term):
        if re.search(rf"(?<![a-z0-9+#]){re.escape(name)}(?![a-z0-9+#])", haystack):
            return True
    return False


@dataclass
class AtsResult:
    score: int
    required_hit: list[str] = field(default_factory=list)
    required_missing: list[str] = field(default_factory=list)
    preferred_hit: list[str] = field(default_factory=list)
    preferred_missing: list[str] = field(default_factory=list)
    title_score: float = 0.0
    format_issues: list[str] = field(default_factory=list)

    @property
    def missing(self) -> list[str]:
        return self.required_missing + self.preferred_missing


def _coverage(text: str, terms: list[str]) -> tuple[list[str], list[str]]:
    hit, miss = [], []
    seen: set[str] = set()
    for term in terms:
        canon = canonical(term)
        if not canon or canon in seen:
            continue
        seen.add(canon)
        (hit if contains(text, term) else miss).append(term)
    return hit, miss


def _title_alignment(text: str, title: str) -> float:
    words = [w for w in normalize(title).split() if len(w) > 2 and w not in {"the", "and", "for", "senior", "junior", "sr", "jr"}]
    if not words:
        return 1.0
    return sum(1 for w in words if contains(text, w)) / len(words)


def format_issues(resume_text: str) -> list[str]:
    issues: list[str] = []
    text = normalize(resume_text)
    if len(text) < 400:
        issues.append("very little extractable text - the PDF may not be machine-readable")
    if not _EMAIL.search(resume_text or ""):
        issues.append("no email address found in the text")
    if not _PHONE.search(resume_text or ""):
        issues.append("no phone number found in the text")
    for name, options in _HEADINGS.items():
        if name == "projects":
            continue  # optional
        if not any(contains(text, o) for o in options):
            issues.append(f"no standard '{name}' heading")
    return issues


def score_resume(resume_text: str, required: list[str], preferred: list[str] | None = None,
                 title: str = "") -> AtsResult:
    text = normalize(resume_text)
    preferred = preferred or []

    req_hit, req_miss = _coverage(text, required)
    pref_hit, pref_miss = _coverage(text, preferred)
    title_score = _title_alignment(text, title)
    issues = format_issues(resume_text)

    req_ratio = len(req_hit) / max(1, len(req_hit) + len(req_miss)) if required else 1.0
    pref_ratio = len(pref_hit) / max(1, len(pref_hit) + len(pref_miss)) if preferred else 1.0
    fmt = max(0.0, 1.0 - 0.34 * len(issues))

    total = 65 * req_ratio + 15 * pref_ratio + 10 * title_score + 10 * fmt
    return AtsResult(
        score=round(total),
        required_hit=req_hit,
        required_missing=req_miss,
        preferred_hit=pref_hit,
        preferred_missing=pref_miss,
        title_score=round(title_score, 2),
        format_issues=issues,
    )
