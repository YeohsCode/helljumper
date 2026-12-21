"""Check real receipt trace ordering and timing. No inference or GUI simulation."""

import json
from pathlib import Path
from statistics import median

from research.live_pair import valid_timing

ROOT = Path("benchmarks/integration/receipts-2026-12-21")
OLD = ROOT.parent / "verification-2026-12-21" / "joint"


def read(path):
    return [json.loads(line) for line in path.read_text().splitlines()]


def events(rows, kind):
    return [r for r in rows if r["kind"] == kind]


def test_same_trials_and_immediate_receipts():
    waits = {OLD: [], ROOT / "final": []}
    for path in sorted(OLD.glob("*.jsonl")):
        baseline = read(path)[0]
        for folder, samples in waits.items():
            rows = read(folder / path.name)
            cfg = rows[0]
            for key in (
                "revision",
                "arm",
                "model",
                "run",
                "region",
                "rules",
                "task",
                "joint",
                "batch_files",
                "speed_files",
            ):
                assert cfg[key] == baseline[key]
            assert (
                cfg["sha256"]["verification_joint.json"]
                == baseline["sha256"]["verification_joint.json"]
            )
            assert all(
                d["transport"]["reported_model"] == cfg["model"]
                for d in events(rows, "decision")
            )
            steps = zip(
                events(rows, "proposal"),
                events(rows, "driver"),
                events(rows, "receipt"),
                strict=True,
            )
            for i, (proposal, driver, receipt) in enumerate(steps, 1):
                assert i == proposal["id"] == driver["id"] == receipt["id"]
                assert proposal["ns"] < driver["ns"] < receipt["ns"]
                assert valid_timing(
                    [
                        i,
                        driver["received_ms"],
                        driver["input_start_ms"],
                        driver["input_end_ms"],
                        driver["checked_ms"],
                    ],
                    i,
                )
                delay = (receipt["ns"] - proposal["ns"]) / 1e6 - driver["checked_ms"]
                if i == 2:
                    assert proposal["action"] == "CLICK"
                    samples.append(delay)
                if folder != OLD:
                    assert cfg["driver"] == "chrome_immediate"
                    assert 0 < delay < 100
                    assert driver["received_ms"] < 100
    assert [len(x) for x in waits.values()] == [4, 4]
    assert [round(median(x)) for x in waits.values()] == [4319, 56]


def test_post_scroll_frames_and_independent_verification():
    for path in sorted((ROOT / "final").glob("*.jsonl")):
        rows = read(path)
        checks = events(rows, "scroll_stable")
        decisions = events(rows, "decision")
        if path.stem == "03-R":
            assert not checks and not events(rows, "recovery")
            assert events(rows, "wake")[0]["source"] == "timer"
            assert decisions[-1]["reply"]["verdict"] == "WAIT"
            assert rows[-1]["outcome"] == "failed"
            continue
        (check,) = checks
        assert events(rows, "proposal")[-1]["action"] == "SCROLL"
        last = events(rows, "receipt")[-1]
        assert last["frame"] < check["first"] <= check["anchor"] == check["frame"] - 2
        assert last["ns"] < check["ns"] < events(rows, "read")[-1]["ns"]
        assess, verify = decisions[-2:]
        assert assess["mode"] == "assess" and verify["mode"] == "verify"
        assert verify["frame"] == check["frame"]
        assert (
            verify["transport"]["conversation"] != assess["transport"]["conversation"]
        )
        assert (
            verify["reply"]["action"] == "DONE" and rows[-1]["outcome"] == "confirmed"
        )


def test_failed_and_interrupted_attempts_preserved():
    for name in ("01-R", "04-R"):
        rows = read(ROOT / "immediate" / f"{name}.jsonl")
        assert rows[-1]["error"] == "ValueError: Viewport changed during verification"
    for group, number in (("continuous", 1), ("stable", 3)):
        rows = read(ROOT / group / "01-R.jsonl")
        assert rows[-1]["outcome"] == "failed"
        assert len(events(rows, "proposal")) == number
        assert len(events(rows, "receipt")) == number - 1
