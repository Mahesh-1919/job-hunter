from pathlib import Path

import pytest

from job_hunter_agent.facts import check_edits
from job_hunter_agent.latex_resume import apply_edits, latex_safe, parse, plain_text

TEX = (Path(__file__).parent / "fixtures" / "resume.tex").read_text()


def test_regions_found_with_stable_ids():
    ids = set(parse(TEX).regions)
    assert {"summary", "skills.Languages", "skills.Backend", "exp1.b1", "exp1.b7"} <= ids
    assert {"proj1.b1", "proj2.b1", "proj3.b3"} <= ids
    assert "exp2.b1" not in ids          # one job only
    assert not any(i.startswith("proj4") for i in ids)  # preamble \newcommand must not count


def test_commented_out_education_is_not_parsed():
    assert "Aditya" not in "".join(r.text for r in parse(TEX).regions.values())


def test_edit_changes_only_its_region():
    p = parse(TEX)
    out = apply_edits(p, {"skills.Languages": "Python, JavaScript, TypeScript, SQL"})
    assert "Python, JavaScript, TypeScript, SQL \\\\" in out
    assert out.replace(", SQL", "") == TEX
    reparsed = parse(out)
    assert reparsed.regions["skills.Languages"].text.endswith("SQL")
    assert reparsed.regions["exp1.b1"].text == p.regions["exp1.b1"].text


def test_multiple_edits_keep_offsets_correct():
    p = parse(TEX)
    out = apply_edits(p, {"exp1.b1": "Short one.", "exp1.b3": "A much longer replacement bullet " * 3, "summary": "New summary."})
    q = parse(out)
    assert q.regions["exp1.b1"].text == "Short one."
    assert q.regions["summary"].text == "New summary."
    assert q.regions["exp1.b2"].text == p.regions["exp1.b2"].text
    assert q.regions["proj3.b3"].text == p.regions["proj3.b3"].text


def test_bad_edits_rejected():
    p = parse(TEX)
    with pytest.raises(KeyError):
        apply_edits(p, {"exp9.b9": "x"})
    with pytest.raises(ValueError):
        apply_edits(p, {"exp1.b1": r"\textbf{unclosed"})


def test_latex_safe_escapes_only_unescaped():
    assert latex_safe("cut cost 30% & time_to_x") == r"cut cost 30\% \& time\_to\_x"
    assert latex_safe(r"already 30\%") == r"already 30\%"


def test_plain_text_is_readable():
    text = plain_text(TEX)
    assert "Professional Summary" in text and "\\textbf" not in text
    assert "30% increase" in text


def test_guard_blocks_invented_skill_and_number():
    p = parse(TEX)
    bad = {"exp1.b4": "Built backend services using Kafka and Redis, cutting latency by 80%."}
    problems = check_edits(p, bad, ["Kafka", "Redis"])
    assert any("Kafka" in x for x in problems)
    assert any("80" in x for x in problems)
    assert not any("Redis" in x for x in problems)


def test_guard_allows_declared_skill_and_reordering():
    p = parse(TEX)
    ok = {"exp1.b4": "Built backend services using Kafka and Redis, keeping latency 25% lower."}
    assert check_edits(p, ok, ["Kafka"], allowed=["Kafka"]) == []


def test_guard_blocks_dropping_an_existing_skill():
    p = parse(TEX)
    shrunk = {"skills.Backend": "Node.js, Express.js, Nest.js, Prisma ORM, Postgres, Redis"}
    problems = check_edits(p, shrunk, [])
    assert any("dropped" in x and "MongoDB" in x for x in problems)


def test_guard_allows_adding_to_a_skill_line():
    p = parse(TEX)
    grown = {"skills.Languages": p.regions["skills.Languages"].text + ", SQL"}
    assert check_edits(p, grown, ["SQL"], allowed=["SQL"]) == []


def test_ascii_punct_replaces_nonbreaking_hyphen():
    from job_hunter_agent.latex_resume import ascii_punct
    assert ascii_punct("cloud‑native “x”") == 'cloud-native "x"'
