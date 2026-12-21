"""Consistency checks on recorded trials only. No browser or model execution."""

import json
from pathlib import Path

from helljumper.models.weights import DEFAULT_OBSERVER, MANIFEST, MINICPM

ROOT = Path("benchmarks/integration")
DATA = ROOT / "chrome-live-2026-12-21"


def read_events(path):
    return [json.loads(line) for line in path.read_text().splitlines()]


def test_chrome_comparison_keeps_failures_and_separates_diagnostics():
    main = set()
    for path in DATA.glob("*.jsonl"):
        rows = read_events(path)
        cfg, end = rows[0], rows[-1]
        original = read_events(
            ROOT / "unseen-live-2026-12-21" / (cfg["run"] + ".jsonl")
        )[0]
        for key in ("arm", "task", "model", "revision", "sha256"):
            assert cfg[key] == original[key]
        assert end["kind"] == "finish"
        if path.stem.startswith("iab-"):
            assert cfg["window"] == original["window"]
        else:
            assert cfg["window"] != original["window"] and cfg["region"] == [
                1,
                88,
                1510,
                1228,
            ]
        if path.stem == cfg["run"]:
            main.add((cfg["arm"], cfg["task"]))
        calls = [row for row in rows if row["kind"] == "decision"]
        assert len(calls) == end["calls"]
        assert sum(c["usage"]["totalTokens"] for c in calls) == end["tokens"]
        assert all(
            c["transport"]["reported_model"] == "gpt-6.1-terra"
            and c["transport"]["image_inputs"] == 1
            for c in calls
        )
        updates = [r for r in rows if r["kind"] == "update"]
        if cfg["arm"] != "pixel" and end["received"]:
            checkpoint = DEFAULT_OBSERVER if cfg["arm"] == "efficient" else MINICPM
            assert cfg["revision"] == MANIFEST[checkpoint]["revision"] and updates
        assert sum(len(u["frames"]) for u in updates) == end["processed"]
        wakes = [r for r in rows if r["kind"] == "wake"]
        assert [r["source"] for r in wakes] == end["wakes"]
        for w in wakes:
            if w["source"] == "efficient":
                assert any(
                    u["frame"] == w["frame"] and u["refresh"] and u["ns"] <= w["ns"]
                    for u in updates
                )
        if end["outcome"] == "confirmed":
            receipts = [r for r in rows if r["kind"] == "receipt"]
            assert len(receipts) == len(wakes) > 0
            for receipt in receipts:
                assert (
                    next(c for c in calls if c["ns"] > receipt["ns"])["frame"]
                    > receipt["frame"]
                )
            assert calls[-1]["mode"] == "verify"
            assert calls[-1]["frame"] > calls[-2]["frame"]
            assert all(c["reply"]["action"] == "DONE" for c in calls[-2:])
    assert main == {
        (arm, task)
        for arm in ("pixel", "efficient", "duplex")
        for task in ("refund", "job", "stay")
    }
