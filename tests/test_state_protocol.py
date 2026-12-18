"""Syntax and bounds only; no model or platform acceptance claims."""

import json

import pytest

from helljumper.harness.plan import parse_plan
from helljumper.harness.stream_control import completion_allowed
from helljumper.streaming.state import parse_location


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


def test_condition_result_requires_a_fact_contract_not_a_bare_yes():
    item = {
        "kind": "CONFIRMED",
        "target": "",
        "text": "",
        "expect": "Search button is quoted in the supplied observation",
    }
    assert parse_plan(json.dumps({"steps": [item]}))[0].kind == "CONFIRMED"
    for bad in ({**item, "expect": ""}, {**item, "text": "YES"}):
        with pytest.raises(ValueError):
            parse_plan(json.dumps({"steps": [bad]}))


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


def test_completion_needs_posted_confirmed_input_and_no_outstanding_input_failure():
    assert not completion_allowed([])
    assert not completion_allowed([{"kind": "WAIT", "status": "model_confirmed"}])
    assert not completion_allowed([{"kind": "CLICK", "status": "unavailable"}])
    confirmed = {"kind": "TYPE", "posted": True, "status": "model_confirmed"}
    assert completion_allowed([confirmed])
    assert not completion_allowed(
        [confirmed, {"kind": "CLICK", "status": "unavailable"}]
    )
    assert not completion_allowed(
        [{"kind": "TYPE", "posted": True, "status": "unverified_input"}, confirmed]
    )
    assert not completion_allowed([{**confirmed, "posted": False}])


def test_failure_and_success_are_separate_terminal_messages():
    stopped = {"kind": "STOP", "target": "", "text": "Target unavailable", "expect": ""}
    assert parse_plan(json.dumps({"steps": [stopped]}))[0].kind == "STOP"
    with pytest.raises(ValueError):
        parse_plan(
            json.dumps(
                {
                    "steps": [
                        {**stopped, "kind": "DONE", "expect": "input contains Paris"}
                    ]
                }
            )
        )
