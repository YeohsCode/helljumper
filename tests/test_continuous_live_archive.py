"""Check recorded evidence and timing relationships, without re-running inference."""

import hashlib
import itertools
import json
from pathlib import Path

from helljumper.models.weights import DEFAULT_OBSERVER, MANIFEST, MINICPM

DATA = Path("benchmarks/integration/continuous-live-2026-12-21")


def events(name):
    return [
        json.loads(line) for line in (DATA / f"{name}.jsonl").read_text().splitlines()
    ]


def test_frozen_chrome_matrix():
    cases = Path("research/continuous_tasks.json")
    expected = [
        (task["key"], arm)
        for task in json.loads(cases.read_text())
        for arm in task["order"]
    ]
    assert len(expected) == len(list(DATA.glob("??-?.jsonl"))) == 9
    baseline = events("01-A")[0]["sha256"]
    assert baseline[cases.name] == hashlib.sha256(cases.read_bytes()).hexdigest()
    for n, (key, arm) in enumerate(expected, 1):
        rows = events(f"{n:02}-{arm}")
        cfg, end = rows[0], rows[-1]
        assert cfg["task"] == key and cfg["sha256"] == baseline
        assert cfg["driver"] == "chrome" and cfg["capacity"] == 3
        assert cfg["arm"] == {"A": "pixel", "B": "efficient", "T": "timer"}[arm]
        assert end["outcome"] == ("failed" if n == 1 else "confirmed")
        if n == 1:
            assert end["wakes"] == [] and end["stage"] == "action-1"
        if key == "role" and arm == "T":
            timer = next(r for r in rows if r["kind"] == "wake")
            assert (
                timer["source"] == "timer"
                and timer["from_ack_ms"] >= cfg["timer_ms"] == 1000
            )


def test_model_and_post_receipt_evidence():
    turns = 0
    for path in DATA.glob("*.jsonl"):
        rows = events(path.stem)
        cfg, end = rows[0], rows[-1]
        updates = [r for r in rows if r["kind"] == "update"]
        assert sum(len(r["frames"]) for r in updates) == end["processed"]
        if cfg["revision"]:
            model = MINICPM if cfg.get("arm") == "duplex" else DEFAULT_OBSERVER
            assert cfg["revision"] == MANIFEST[model]["revision"] and updates
            assert [u["commit"] for u in updates] == list(range(1, len(updates) + 1))
            if model == DEFAULT_OBSERVER:
                assert all(u["generation"] == 1 and u["gap"] == 0 for u in updates)
                assert all(
                    u["comparison"] == "Yes" and u["extra_vision"] == 0
                    for u in updates
                    if u["refresh"]
                )
        if end["kind"] == "quiet_end":
            assert end["calls"] == 0
            continue
        decisions = [r for r in rows if r["kind"] == "decision"]
        assert len(decisions) == end["calls"]
        turns += len(decisions)
        assert sum(r["usage"]["totalTokens"] for r in decisions) == end["tokens"]
        for d in decisions:
            t = d["transport"]
            assert t["reported_model"] == "gpt-6.1-terra" and t["image_inputs"] == 1
            assert "thread_id" not in t and "turn_id" not in t
        for w in (
            r for r in rows if r["kind"] == "wake" and r["source"] == "efficient"
        ):
            assert any(
                u["frame"] == w["frame"] and u["refresh"] and u["ns"] <= w["ns"]
                for u in updates
            )
        if end["outcome"] == "confirmed":
            receipts = [r for r in rows if r["kind"] == "receipt"]
            assert len(receipts) == len(end["wakes"]) > 0
            for ack in receipts:
                read = next(
                    r for r in rows if r["kind"] == "read" and r["ns"] > ack["ns"]
                )
                assert read["frame"] > ack["frame"] and read["inputs"] == ack["id"]
            assert decisions[-1]["mode"] == "verify"
            assert decisions[-1]["frame"] > decisions[-2]["frame"]
            assert all(d["reply"]["action"] == "DONE" for d in decisions[-2:])
    assert turns == 44


def test_quiet_shadow_retains_new_images():
    for name in ("focused", "edit", "toggle"):
        rows = events("shadow-" + name)
        states = {r["frame"]: r["repeated"] for r in rows if r["kind"] == "state"}
        refresh = [
            r["frame"]
            for r in rows
            if r["kind"] == "update" and r["refresh"] and r["frame"] in states
        ]
        assert refresh and states
        if name == "focused":
            assert len(refresh) == 23 and all(states.values())
        else:
            first_new = next(f for f in states if not states[f])
            assert all(states[f] for f in refresh if f < first_new)
            assert not states[next(f for f in refresh if f >= first_new)]


def test_capture_pressure_and_duplex_recovery():
    small, large = json.loads((DATA / "pressure.json").read_text())
    assert [small["capacity"], large["capacity"]] == [3, 12]
    for run in (small, large):
        samples = run["samples"]
        assert len(samples) == 12 and any(x["changed"] for x in samples)
        assert all(a["frame"] < b["frame"] for a, b in itertools.pairwise(samples))
    assert small["samples"][-1]["complete_discarded"] == 1
    assert [g for s in small["samples"] for g in s["gaps"]] == ["capture_dropped_1"]
    assert large["samples"][-1]["complete_discarded"] == 0
    for name in ("03-C", "05-C", "07-C"):
        rows = events("recovery-" + name)
        assert any(r["kind"] == "receipt" for r in rows)
        assert all(r["listen"] for r in rows if r["kind"] == "update")
        end = rows[-1]
        assert end["queue_capacity"] == 3 and end["idle_discarded"] > 0
        assert end["complete_discarded"] == 0
