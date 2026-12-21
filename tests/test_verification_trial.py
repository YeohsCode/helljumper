"""Audit the archived Chrome runs. These checks do not perform inference."""

import hashlib
import json
from pathlib import Path

from research.live_unseen import schedule
from research.verification_trial import viewport_decision

ROOT = Path("benchmarks/integration/verification-2026-12-21")


def events(rows, kind):
    return [r for r in rows if r["kind"] == kind]


def read_log(path):
    return [json.loads(line) for line in path.read_text().splitlines()]


def test_schedule_and_session_isolation():
    sessions = set()
    calls = 0
    for group in ("main", "extra", "recheck", "joint"):
        name = "trial" if group == "main" else group
        cases = Path(f"research/verification_{name}.json")
        tasks = schedule(cases)
        logs = sorted((ROOT / group).glob("*.jsonl"))
        assert [p.stem for p in logs] == list(tasks)
        versions = set()
        for path in logs:
            rows = read_log(path)
            cfg = rows[0]
            versions.add(cfg["verification_sha256"])
            assert (
                cfg["sha256"][cases.name]
                == hashlib.sha256(cases.read_bytes()).hexdigest()
            )
            assert cfg["task"] == tasks[path.stem]["key"]
            assert cfg["phase"] == path.stem[-1]
            assert cfg["run"] == path.stem
            assert cfg["prepare_verifier"] and cfg["prepare_planner"] == (
                cfg["phase"] == "B"
            )
            prepared = events(rows, "prepared")
            expected = ["plan", "verify"] if cfg["prepare_planner"] else ["verify"]
            assert sorted(r["mode"] for r in prepared) == expected
            assert all(r["turns"] == 0 for r in prepared)
            decisions = events(rows, "decision")
            assert rows[-1]["calls"] == len(decisions)
            calls += len(decisions)
            planner = None
            turn = 0
            for read, decision in zip(events(rows, "read"), decisions, strict=True):
                assert read["ns"] < decision["ns"]
                assert (read["frame"], read["mode"]) == (
                    decision["frame"],
                    decision["mode"],
                )
                t = decision["transport"]
                assert t["reported_model"] == "gpt-6.1-terra"
                assert "thread_id" not in t and "turn_id" not in t
                cid = t["conversation"]
                if decision["mode"] == "plan":
                    turn += 1
                    if planner is None:
                        assert cid not in sessions
                        planner = cid
                    assert (
                        cid == planner and t["persistent"] and t["session_turn"] == turn
                    )
                else:
                    assert cid not in sessions
                    assert not t["persistent"] and t["session_turn"] == 1
                sessions.add(cid)
        assert len(versions) == 1
    assert (len(sessions), calls) == (46, 67)


def test_scroll_requires_direction_and_new_evidence():
    recovered = set()
    for path in ROOT.glob("*/*.jsonl"):
        rows = read_log(path)
        proposals = events(rows, "proposal")
        receipts = events(rows, "receipt")
        assert [p["id"] for p in proposals] == [r["id"] for r in receipts]
        scrolls = [p for p in proposals if p["action"] == "SCROLL"]
        recovery = events(rows, "recovery")
        assert len(scrolls) == len(recovery) <= 1
        decisions = events(rows, "decision")
        for d in decisions:
            if d["mode"] not in ("assess", "locate"):
                continue
            request = viewport_decision(json.dumps(d["reply"]), d["mode"] == "assess")
            if request.action == "WAIT":
                assert not scrolls and rows[-1]["outcome"] == "failed"
                assert d == decisions[-1]
            if request.action == "SCROLL":
                assert recovery[0]["direction"] == request.args
                assert recovery[0]["frame"] == d["frame"]
                assert d["ns"] < recovery[0]["ns"]
        if not scrolls:
            continue
        recovered.add((path.parent.name, path.stem))
        assert proposals[-1] == scrolls[0]
        assert decisions[-2]["mode"] in ("assess", "locate")
        assert events(rows, "effect")[-1]["id"] == proposals[-2]["id"]
        assert events(rows, "effect")[-1]["ns"] < recovery[0]["ns"] < scrolls[0]["ns"]
        assert scrolls[0]["ns"] < receipts[-1]["ns"] < events(rows, "read")[-1]["ns"]
        final = decisions[-1]
        assert final["frame"] > receipts[-1]["frame"]
        assert final["mode"] == "verify" and final["reply"]["action"] == "DONE"
    assert recovered == {
        ("main", "07-R"),
        ("recheck", "01-R"),
        ("joint", "01-R"),
        ("joint", "02-R"),
        ("joint", "04-R"),
    }


def test_contradictions_and_original_failure_retained():
    for name in ("main/10-N", "extra/02-N"):
        rows = read_log(ROOT / f"{name}.jsonl")
        assert not events(rows, "proposal")
        assert events(rows, "decision")[-1]["reply"]["direction"] == "WAIT"
    original = read_log(ROOT / "extra/01-R.jsonl")
    assert original[-1]["outcome"] == "failed"
    for name in ("recheck/01-R", "joint/03-R", "joint/04-R"):
        rows = read_log(ROOT / f"{name}.jsonl")
        (blocked,) = events(rows, "blocked_after_input")
        assert events(rows, "receipt")[1]["ns"] < blocked["ns"]
        assert blocked["inputs"] == 2
    negative = read_log(ROOT / "joint/03-R.jsonl")
    assert events(negative, "decision")[-1]["reply"]["verdict"] == "WAIT"
    assert not events(negative, "recovery")
    assert negative[-1]["outcome"] == "failed"
