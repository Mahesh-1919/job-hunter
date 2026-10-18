import json

import pytest

from job_hunter_agent.llm import parse_json_loose


def test_plain_json():
    assert parse_json_loose('{"a": 1}') == {"a": 1}


def test_markdown_fenced():
    text = 'Sure! Here it is:\n```json\n{"score": 82, "reasons": "good fit"}\n```\nHope that helps.'
    assert parse_json_loose(text) == {"score": 82, "reasons": "good fit"}


def test_braces_inside_strings_do_not_terminate_early():
    payload = {"cover_letter": "we build {amazing} things", "n": 2}
    assert parse_json_loose("preamble " + json.dumps(payload)) == payload


def test_nested_objects_and_escapes():
    payload = {"a": {"b": ['{"not": "an end"}', "line\\nbreak"]}}
    assert parse_json_loose(json.dumps(payload)) == payload


def test_no_json_raises():
    with pytest.raises(ValueError):
        parse_json_loose("I could not find any jobs today.")
