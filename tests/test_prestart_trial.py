"""Audit recorded session boundaries and clocks, without generating responses."""

import hashlib
import json
from pathlib import Path

from helljumper.models.weights import DEFAULT_OBSERVER, MANIFEST
from research.live_unseen import schedule

ROOT = Path("benchmarks/integration/prestart-2026-12-21")
TASKS = Path("research/prestart_tasks.json")


def read(path):
    return [json.loads(line) for line in (ROOT / path).read_text().splitlines()]


def test_relay_timeout_precedes_task_clock():
    rows = read("main/06-A.jsonl")
    assert [r["kind"] for r in rows] == ["config", "loaded", "finish"]
    end = rows[-1]
    assert end["outcome"] == "failed" and "TimeoutError" in end["error"]
    assert end["received"] == end["calls"] == 0 and end["elapsed"] is None


def test_prestart_session_boundaries():
    seen = set()
    base = read("main/01-A.jsonl")[0]
    for run, task in schedule(TASKS).items():
        group = "resume" if run == "06-A" else "main"
        rows = read(f"{group}/{run}.jsonl")
        cfg, loaded, begin, *events, end = rows
        warm = run.endswith("-B")
        assert cfg["run"] == run and cfg["task"] == task["key"]
        for k in (
            "speed_files",
            "sha256",
            "batch_files",
            "rules",
            "region",
            "revision",
        ):
            assert cfg[k] == base[k]
        assert (
            cfg["sha256"][TASKS.name] == hashlib.sha256(TASKS.read_bytes()).hexdigest()
        )
        assert cfg["revision"] == MANIFEST[DEFAULT_OBSERVER]["revision"]
        assert cfg["parallel_final"] and cfg["persistent"] and cfg["max_steps"] == 1
        assert cfg["require_delta_for_refresh"] and cfg["prestart"] == warm
        assert loaded["kind"] == "loaded" and begin["kind"] == "begin"
        assert abs((end["ns"] - begin["ns"]) / 1e9 - end["elapsed_wall"]) < 0.01
        assert end["elapsed_wall"] >= end["elapsed"] and end["outcome"] == "confirmed"
        assert end["processed"] == sum(
            len(e["frames"]) for e in events if e["kind"] == "update"
        )
        prep = [e for e in events if e["kind"] == "prepared"]
        assert sorted(e["mode"] for e in prep) == (["plan", "verify"] if warm else [])
        for e in prep:
            assert e["turns"] == 0 and e["model"] == "gpt-6.1-terra"
            assert set(e["timings_ms"]) == {"initialize", "thread/start"}
            first_read = next(
                x for x in events if x["kind"] == "read" and x["mode"] == e["mode"]
            )
            assert begin["ns"] < e["ns"] < first_read["ns"]
        decisions = [e for e in events if e["kind"] == "decision"]
        assert len(decisions) == end["calls"] == 3
        assert [e["mode"] for e in decisions] == ["plan", "plan", "verify"]
        ids = []
        for n, e in enumerate(decisions):
            tr = e["transport"]
            assert tr["reported_model"] == "gpt-6.1-terra" and tr["image_inputs"] == 1
            assert "turn_id" not in tr and "thread_id" not in tr
            assert tr["session_turn"] == [1, 2, 1][n] and tr["persistent"] == (n < 2)
            ids.append(tr["conversation"])
            for method in ("initialize", "thread/start"):
                assert (method in e["timings_ms"]) == (not warm and n != 1)
            assert "first_delta" in e["timings_ms"]
        assert ids[0] == ids[1] != ids[2] and seen.isdisjoint(ids)
        seen.update(ids)
        assert "thread/unsubscribe" in decisions[-1]["timings_ms"]
        receipts = [x for x in events if x["kind"] == "receipt"]
        for ack, check, decision in zip(
            receipts,
            [x for x in events if x["kind"] == "effect"],
            decisions[1:],
            strict=True,
        ):
            assert ack["frame"] < check["minimum"] <= decision["frame"]
            assert check["same_commit"]
            assert all(a["additional_vision_calls"] == 0 for a in check["answers"])


def test_read_only_verification_pairs():
    cfg, *records = read("verify.jsonl")
    assert cfg["lead_s"] == 8 and len(cfg["image_sha256"]) == 64
    decisions = [e for e in records if e["kind"] == "decision"]
    assert [(e["trial"], e["arm"]) for e in decisions] == [
        (i, arm) for i, (order, _) in enumerate(cfg["goals"]) for arm in order
    ]
    assert [e["turns"] for e in records if e["kind"] == "prepared"] == [0] * 4
    for e in decisions:
        assert e["model"] == "gpt-6.1-terra"
        assert e["reply"]["action"] == ("DONE" if e["trial"] == 0 else "WAIT")
        assert e["reply"]["evidence"].strip()
        assert ("thread/start" in e["timings_ms"]) == (e["arm"] == "A")
        assert e["total_s"] - e["request_s"] >= (8 if e["arm"] == "B" else 0)
