"""Audit the recorded live trials. These checks do not run or grade a model."""

import json
from pathlib import Path

from helljumper.models.weights import DEFAULT_OBSERVER, MANIFEST, MINICPM

DATA = Path("benchmarks/integration/paired-live-2026-12-21")


def test_matched_live_trials_keep_terra_vision_and_confirmation():
    pairings = set()
    turns = set()
    for path in DATA.glob("*.jsonl"):
        rows = [json.loads(line) for line in path.read_text().splitlines()]
        config, end = rows[0], rows[-1]
        assert config["kind"] == "config" and end["kind"] == "finish"
        calls = [r for r in rows if "transport" in r]
        assert len(calls) == end["calls"]
        assert sum(r["usage"]["totalTokens"] for r in calls) == end["tokens"]
        for call in calls:
            info = call["transport"]
            assert info["reported_model"] == "gpt-6.1-terra"
            assert info["image_inputs"] == int(call["kind"] == "visual_index")
            assert info["turn_id"] not in turns
            turns.add(info["turn_id"])
        receipts = [r for r in rows if r["kind"] == "receipt"]
        if path.stem == "01-A":
            assert not receipts and end["outcome"] == "failed"
            continue
        key = (config["city"], config["arm"])
        assert key not in pairings
        pairings.add(key)
        indexes = [r for r in calls if r["kind"] == "visual_index"]
        plans = [r for r in calls if r["kind"] == "plan"]
        assert len({r["transport"]["thread_id"] for r in plans}) == 1
        assert [r["transport"]["session_turn"] for r in plans] == list(
            range(1, len(plans) + 1)
        )
        assert len(indexes) == len(receipts) + 1
        for receipt, later in zip(receipts, indexes[1:], strict=True):
            assert receipt["frame"] < later["frame"]
            assert receipt["ns"] < later["ns"]
        assert indexes[0]["empty"] and not indexes[0]["menu_open"]
        assert indexes[1]["menu_open"] and indexes[2]["city_matches"]
        if end["outcome"] == "confirmed":
            assert len(indexes) == 4 and len(plans) == 2
            assert indexes[3]["city_matches"] and not indexes[3]["menu_open"]
        else:
            assert end["stage"] == "verify-2" and len(receipts) == 2
        updates = [r for r in rows if r["kind"] == "update"]
        if config["arm"] == "pixel":
            assert not updates
        else:
            model = DEFAULT_OBSERVER if config["arm"] == "efficient" else MINICPM
            assert config["revision"] == MANIFEST[model]["revision"]
            assert sum(len(r["frames"]) for r in updates) == end["processed"] > 0
            assert [r["commit"] for r in updates] == list(range(1, len(updates) + 1))
    assert pairings == {
        (c, a)
        for c in ("Manchester", "Edinburgh", "Liverpool")
        for a in ("pixel", "efficient", "duplex")
    }
