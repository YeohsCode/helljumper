"""Image arithmetic and historical experiment consistency only."""

import hashlib
import json
from collections import Counter
from pathlib import Path

from PIL import Image

from helljumper.contracts import Frame
from helljumper.models.weights import DEFAULT_OBSERVER, MANIFEST
from research.caret import CaretObserver

ROOT = Path("benchmarks/integration/speed-2026-12-21")
TASKS = Path("research/speed_tasks.json")


def load(name):
    return list(map(json.loads, (ROOT / (name + ".jsonl")).read_text().splitlines()))


def test_periodic_patch_requires_reversal_and_resets():
    observer = CaretObserver()
    blank = Image.new("RGB", (200, 200))
    patch = blank.copy()
    box = (13, 24, 15, 39)
    patch.paste("white", box)
    moved = blank.copy()
    moved.paste("white", (16, 24, 18, 39))
    samples = [blank, patch, blank, patch, moved, blank, moved, blank]
    hits = [observer.observe(Frame(i, i * 500, pix)) for i, pix in enumerate(samples)]
    assert hits == [None, None, None, box, None, None, None, (16, 24, 18, 39)]
    assert observer.observe(Frame(8, 4900, moved)) is None
    assert observer.observe(Frame(9, 5400, blank, discontinuity="gap")) is None
    assert observer.observe(Frame(10, 5900, moved)) is None


def test_timing_trials_have_independent_verification():
    common = load("01-A")[0]
    tasks = json.loads(TASKS.read_text())
    order = [(t["key"], arm) for t in tasks for arm in t["order"]]
    assert (
        common["sha256"][TASKS.name] == hashlib.sha256(TASKS.read_bytes()).hexdigest()
    )
    conversations = set()
    counts = Counter()
    for i, (task, arm) in enumerate(order, 1):
        run = f"{i:02d}-{arm}"
        rows = load(run)
        cfg, end = rows[0], rows[-1]
        assert cfg["task"] == task and cfg["run"] == run
        for key in ("speed_files", "batch_files", "sha256"):
            assert cfg[key] == common[key]
        assert cfg["revision"] == MANIFEST[DEFAULT_OBSERVER]["revision"]
        assert cfg["persistent"] == cfg["parallel_final"] == (arm == "B")
        assert end["outcome"] == "confirmed" and end["processed"] > 0
        updates = {x["commit"]: x for x in rows if x["kind"] == "update"}
        assert sum(len(x["frames"]) for x in updates.values()) == end["processed"]
        decisions = [x for x in rows if x["kind"] == "decision"]
        assert len(decisions) == end["calls"]
        plans = decisions[:-1]
        final = decisions[-1]
        threads = {d["transport"]["conversation"] for d in plans}
        assert len(threads) == (1 if arm == "B" else len(plans))
        assert final["mode"] == "verify" and final["reply"]["action"] == "DONE"
        assert final["transport"]["conversation"] not in threads
        threads.add(final["transport"]["conversation"])
        assert conversations.isdisjoint(threads)
        conversations.update(threads)
        for d in decisions:
            t = d["transport"]
            assert t["reported_model"] == "gpt-6.1-terra" and t["image_inputs"] == 1
            assert not {"thread_id", "turn_id"}.intersection(t)
            assert d["timings_ms"]["first_delta"] > 0
        receipts = [x for x in rows if x["kind"] == "receipt"]
        effects = [x for x in rows if x["kind"] == "effect"]
        assert len(plans) == len(receipts) == len(effects)
        for ack, check in zip(receipts, effects, strict=True):
            assert ack["id"] == check["id"] and ack["frame"] < check["minimum"]
            for a in check["answers"]:
                assert a["frame"] == updates[a["commit"]]["frame"] >= check["minimum"]
                assert (
                    a["additional_vision_calls"] == 0 and a["callback_ns"] > ack["ns"]
                )
        (verify_read,) = [
            x for x in rows if x["kind"] == "read" and x["mode"] == "verify"
        ]
        assert verify_read["frame"] == final["frame"] > receipts[-1]["frame"]
        assert (verify_read["ns"] < effects[-1]["ns"]) == (arm == "B")
        assert effects[-1]["ns"] < end["ns"]
        counts.update(x["kind"] for x in rows)
    assert (counts["receipt"], counts["decision"], counts["parallel_final"]) == (
        10,
        16,
        3,
    )


def test_input_deltas():
    for name in ("overhead", "extended"):
        config, *results = load(name)
        assert config["skills"] == 11
        size = {r["label"]: r["usage"]["inputTokens"] for r in results}
        assert size["original"] - size["short_rules"] == 288
        assert size["short_rules"] - size["short_context"] == 59
        assert size["short_context"] - size["no_schema"] == 112
        assert size["original"] - size["original_no_skills"] == 303
        assert size["minimal"] - size["minimal_no_skills"] == 303
