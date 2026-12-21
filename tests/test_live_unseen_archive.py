"""Check recorded trial integrity only. No rerun or independent UI grading."""

import hashlib
import json
from pathlib import Path

from helljumper.models.weights import DEFAULT_OBSERVER, MANIFEST, MINICPM

DATA = Path("benchmarks/integration/unseen-live-2026-12-21")
CASES = Path("research/live_unseen.json")


def test_new_trials_share_protocol_and_use_post_receipt_frames():
    expected = [
        (task["key"], arm)
        for task in json.loads(CASES.read_text())
        for arm in task["order"]
    ]
    arms = {"A": "pixel", "B": "efficient", "C": "duplex"}
    hashes = []
    files = sorted(DATA.glob("*.jsonl"))
    assert len(files) == len(expected) + 1
    for path in files:
        rows = [json.loads(line) for line in path.read_text().splitlines()]
        cfg, end = rows[0], rows[-1]
        hashes.append(cfg["sha256"])
        calls = [r for r in rows if r["kind"] == "decision"]
        assert len(calls) == end["calls"]
        assert sum(c["usage"]["totalTokens"] for c in calls) == end["tokens"]
        assert all(
            c["transport"]["reported_model"] == "gpt-6.1-terra"
            and c["transport"]["image_inputs"] == 1
            for c in calls
        )
        receipts = [r for r in rows if r["kind"] == "receipt"]
        if path.stem == "01-A-invalid":
            assert not receipts and end["outcome"] == "failed"
            continue
        task, arm = expected[int(path.stem[:2]) - 1]
        assert cfg["run"] == path.stem and arm == path.stem[-1]
        assert cfg["task"] == task and cfg["arm"] == arms[arm]
        assert len(receipts) == len(end["wakes"])
        for receipt in receipts:
            following = next(c for c in calls if c["ns"] > receipt["ns"])
            assert following["frame"] > receipt["frame"]
        if end["outcome"] == "confirmed":
            assert receipts and calls[-1]["mode"] == "verify"
            assert calls[-1]["frame"] > calls[-2]["frame"]
            assert all(
                c["reply"]["action"] == "DONE" and c["reply"]["evidence"]
                for c in calls[-2:]
            )
        updates = [r for r in rows if r["kind"] == "update"]
        assert sum(len(u["frames"]) for u in updates) == end["processed"]
        if arm == "A":
            assert not updates and cfg["revision"] is None
        else:
            checkpoint = DEFAULT_OBSERVER if arm == "B" else MINICPM
            assert updates and cfg["revision"] == MANIFEST[checkpoint]["revision"]
    assert all(h == hashes[0] for h in hashes)
    assert hashes[0][CASES.name] == hashlib.sha256(CASES.read_bytes()).hexdigest()
