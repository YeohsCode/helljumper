"""Syntax and bounds only; no model or platform acceptance claims."""

import json

import pytest

from helljumper.harness.plan import parse_plan
from helljumper.streaming.state import condition_answer, parse_location


def test_grounding_rejects_ambiguous_malformed_and_boolean_coordinates():
    assert (
        parse_location('{"found":true,"x":500,"y":200,"evidence":"Search"}')["x"] == 500
    )
    for text in (
        '{"found":false,"x":0,"y":0,"evidence":"unknown"}',
        '{"found":true,"x":true,"y":200,"evidence":"Search"}',
        '{"found":true,"x":1001,"y":200,"evidence":"Search"}',
        '{"found":true,"x":500,"y":200,"evidence":""}',
        '```json\n{"found":true,"x":500,"y":200,"evidence":"Search"}\n```',
    ):
        assert parse_location(text) is None


def test_conditions_require_explicit_whole_answers():
    assert condition_answer("YES.") is True
    assert condition_answer("no") is False
    for text in ("UNKNOWN", "probably yes", "not YES", "YES but I cannot see it"):
        assert condition_answer(text) is None


def test_short_plans_require_targets_conditions_and_whitelisted_inputs():
    steps = [
        {
            "kind": "CLICK",
            "target": "destination input",
            "text": "",
            "expect": "destination input shows a caret",
        },
        {
            "kind": "TYPE",
            "target": "destination input",
            "text": "Paris",
            "expect": "destination input contains Paris",
        },
    ]
    assert len(parse_plan(json.dumps({"steps": steps}))) == 2
    for bad in (
        {"steps": []},
        {"steps": steps * 3},
        {"steps": [{**steps[0], "target": ""}]},
        {"steps": [{**steps[1], "target": ""}]},
        {"steps": [{**steps[1], "expect": ""}]},
        {"steps": [{**steps[1], "kind": "EXECUTE"}]},
        {"steps": [{**steps[1], "kind": "HOTKEY", "text": "cmd+q"}]},
    ):
        with pytest.raises(ValueError):
            parse_plan(json.dumps(bad))
