"""Audit real paired traces and the arithmetic used to qualify a refresh."""

import hashlib
import json
from pathlib import Path

from helljumper.models.weights import DEFAULT_OBSERVER, MANIFEST
from research.caret import changed_after_input

ROOT = Path("benchmarks/integration/reuse-2026-12-21")
TASKS = Path("research/reuse_tasks.json")


def read(run, group="main"):
    return list(
        map(json.loads, (ROOT / group / (run + ".jsonl")).read_text().splitlines())
    )


def test_refresh_source_must_cover_new_delta():
    observations = [(50, 100), (52, 130), (57, 180)]
    assert not changed_after_input(observations, 50, 57, None)
    assert not changed_after_input(observations, 50, 52, 131)
    assert not changed_after_input(observations, 52, 56, 110)
    assert changed_after_input(observations, 50, 52, 130)
    assert changed_after_input(observations, 52, 58, 160)


def test_matched_chrome_sessions():
    cfg = read("01-A")[0]
    assert cfg["sha256"][TASKS.name] == hashlib.sha256(TASKS.read_bytes()).hexdigest()
    order = [
        (task["key"], arm)
        for task in json.loads(TASKS.read_text())
        for arm in task["order"]
    ]
    seen = set()
    for n, (key, arm) in enumerate(order, 1):
        run = f"{n:02d}-{arm}"
        rows = read(run)
        config, end = rows[0], rows[-1]
        assert config["task"] == key and config["run"] == run
        for k in (
            "speed_files",
            "sha256",
            "batch_files",
            "rules",
            "region",
            "capacity",
            "timer_ms",
        ):
            assert config[k] == cfg[k]
        assert config["revision"] == MANIFEST[DEFAULT_OBSERVER]["revision"]
        assert (
            config["reuse_only"]
            and config["parallel_final"]
            and config["max_steps"] == 1
        )
        assert config["persistent"] == (arm == "B")
        assert end["outcome"] == "confirmed" and end["calls"] == 3
        first, second, final = [x for x in rows if x["kind"] == "decision"]
        assert first["mode"] == second["mode"] == "plan"
        assert final["mode"] == "verify" and final["reply"]["action"] == "DONE"
        ids = []
        for item in (first, second, final):
            tr = item["transport"]
            assert tr["reported_model"] == "gpt-6.1-terra" and tr["image_inputs"] == 1
            assert "thread_id" not in tr and "turn_id" not in tr
            ids.append(tr["conversation"])
        assert (ids[0] == ids[1]) == (arm == "B")
        assert ids[2] not in ids[:2] and seen.isdisjoint(ids)
        seen.update(ids)
        assert second["transport"]["session_turn"] == (2 if arm == "B" else 1)
        assert end["processed"] == sum(
            len(x["frames"]) for x in rows if x["kind"] == "update"
        )
        for i, next_read in enumerate((second, final), 1):
            proposal, driver, ack, check = [
                next(x for x in rows if x["kind"] == k and x["id"] == i)
                for k in ("proposal", "driver", "receipt", "effect")
            ]
            elapsed = (ack["ns"] - proposal["ns"]) / 1e6
            assert (
                0
                <= driver["received_ms"]
                <= driver["input_start_ms"]
                <= driver["input_end_ms"]
                <= driver["checked_ms"]
                <= elapsed + 1
            )
            assert next_read["frame"] >= check["minimum"] > ack["frame"]
            assert check["same_commit"] and all(
                a["frame"] >= check["minimum"] and a["additional_vision_calls"] == 0
                for a in check["answers"]
            )
        assert any(x["kind"] == "parallel_final" for x in rows)


def test_guarded_rechecks():
    ignored = 0
    for run in ("05-B", "06-A"):
        data = read(run, "guard")
        assert (
            data[0]["require_delta_for_refresh"] and data[-1]["outcome"] == "confirmed"
        )
        events = [
            (r["frame"], r["callback_ns"]) for r in data if r["kind"] == "other_delta"
        ]
        for event in data:
            if event["kind"] == "ignored_refresh":
                assert not changed_after_input(
                    events, event["anchor"], event["frame"], event["input_start_ns"]
                )
                ignored += 1
        (wake,) = [
            x for x in data if x["kind"] == "wake" and x["source"] == "efficient"
        ]
        prop = next(
            x for x in data if x["kind"] == "proposal" and x["id"] == wake["id"]
        )
        driver = next(
            x for x in data if x["kind"] == "driver" and x["id"] == wake["id"]
        )
        assert changed_after_input(
            events,
            wake["anchor"],
            wake["frame"],
            prop["ns"] + driver["input_start_ms"] * 1_000_000,
        )
    assert ignored == 1
