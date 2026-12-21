"""Pure input checks and consistency of archived measurements, no inference."""

import hashlib
import json
from collections import Counter
from pathlib import Path

import pytest
from PIL import Image

from helljumper.harness.visual_batch import OutsideTarget, local_change, parse
from helljumper.models.weights import DEFAULT_OBSERVER, MANIFEST

ROOT = Path("benchmarks/integration/batch-live-2026-12-21")
CASES = Path("research/batch_tasks.json")


def events(group, run):
    return list(
        map(json.loads, (ROOT / group / (run + ".jsonl")).read_text().splitlines())
    )


def test_real_plan_scope_and_region_veto():
    data = next(x["reply"] for x in events("main", "02-M") if x["kind"] == "decision")
    raw = json.dumps(data)
    literal = data["steps"][1]["args"]
    (click, entry), final = parse(raw, 2, literal, None)
    assert final
    for limit, allowed in [(1, literal), (2, "")]:
        with pytest.raises(ValueError):
            parse(raw, limit, allowed, None)
    with pytest.raises(ValueError, match="Unbound"):
        parse(json.dumps({**data, "steps": data["steps"][1:]}), 1, literal, None)
    before = Image.new("RGB", (1000, 1000))
    after = before.copy()
    assert local_change(before, after, click, entry) == "no_target_change"
    after.putpixel(tuple(map(int, click.args.split())), (255, 255, 255))
    assert not local_change(before, after, click, entry)
    after.putpixel((0, 0), (255, 255, 255))
    assert local_change(before, after, click, entry) == "outside_target"
    for group in ("main", "guarded"):
        invalid = next(
            x["reply"] for x in events(group, "08-M") if x["kind"] == "decision"
        )
        with pytest.raises(OutsideTarget):
            parse(json.dumps(invalid), 2, invalid["steps"][1]["args"], None)


@pytest.mark.parametrize("group", ["main", "guarded"])
def test_matrix_source_frames_and_conversations(group):
    tasks = json.loads(CASES.read_text())
    schedule = [(t["key"], arm) for t in tasks for arm in t["order"]]
    common = events(group, "01-S")[0]
    assert (
        common["sha256"][CASES.name] == hashlib.sha256(CASES.read_bytes()).hexdigest()
    )
    stats = Counter()
    for n, (key, arm) in enumerate(schedule, 1):
        rows = events(group, f"{n:02d}-{arm}")
        cfg, end = rows[0], rows[-1]
        assert cfg["task"] == key and cfg["max_steps"] == (1 if arm == "S" else 2)
        assert cfg["revision"] == MANIFEST[DEFAULT_OBSERVER]["revision"]
        assert (
            cfg["sha256"] == common["sha256"]
            and cfg["batch_files"] == common["batch_files"]
        )
        calls = [r for r in rows if r["kind"] == "decision"]
        assert (
            end["calls"] == len(calls)
            and sum(c["usage"]["totalTokens"] for c in calls) == end["tokens"]
        )
        assert all(
            c["transport"]["reported_model"] == "gpt-6.1-terra"
            and c["transport"]["image_inputs"] == 1
            for c in calls
        )
        plans = [c["transport"] for c in calls if c["mode"] == "plan"]
        assert all(
            t["persistent"] and t["conversation"] == plans[0]["conversation"]
            for t in plans
        )
        assert [t["session_turn"] for t in plans] == list(range(1, len(plans) + 1))
        stats[arm] += len(calls)
        receipts = [x for x in rows if x["kind"] == "receipt"]
        effects = [x for x in rows if x["kind"] == "effect"]
        assert len(effects) == len(receipts) == len(end["wakes"])
        updates = {x["commit"]: x for x in rows if x["kind"] == "update"}
        assert sum(len(x["frames"]) for x in updates.values()) == end["processed"] > 0
        for ack, check in zip(receipts, effects, strict=True):
            assert ack["id"] == check["id"] and check["minimum"] > ack["frame"]
            answers = check.get("answers", [check])
            for a in answers:
                assert a["frame"] == updates[a["commit"]]["frame"] >= check["minimum"]
                assert a["callback_ns"] > ack["ns"] and a["generation"] == 1
                assert a["additional_vision_calls"] == 0 and a["finish_reason"] == "eos"
            if group == "guarded":
                assert check["same_commit"] and check["valid"]
                assert answers[0]["commit"] == answers[1]["commit"]
                texts = [a["text"].upper() for a in answers]
                assert (check["status"] == "yes") == (texts == ["YES", "NO"])
                stats["conflicts"] += texts == ["YES", "YES"]
        for x in rows:
            if x["kind"] == "step" and x["index"]:
                stats["continued"] += 1
                prior = next(e for e in reversed(effects) if e["ns"] < x["ns"])
                assert prior["status"] == "yes" and arm == "M"
            if x["kind"] == "reject":
                assert not any(
                    y["kind"] == "step" and y["plan"] == x["plan"] for y in rows
                )
        if end["outcome"] == "confirmed":
            assert (
                receipts
                and calls[-1]["mode"] == "verify"
                and calls[-1]["reply"]["action"] == "DONE"
            )
            assert calls[-1]["transport"]["conversation"] != plans[0]["conversation"]
            assert calls[-1]["frame"] > receipts[-1]["frame"]
            stats["confirmed"] += 1
        else:
            assert group == "main" and n >= 7 and not receipts
    assert (
        stats["S"],
        stats["M"],
        stats["confirmed"],
        stats["continued"],
        stats["conflicts"],
    ) == ((14, 14, 8, 0, 13) if group == "guarded" else (10, 8, 6, 2, 0))


def test_stop_and_negative_measurements():
    assert not any(x["kind"] == "proposal" for x in events("stop", "02-M"))
    rows = events("stop2", "02-M")
    assert any(x["kind"] == "step" and x["remaining"] == 1 for x in rows)
    assert [x["action"] for x in rows if x["kind"] == "proposal"] == ["CLICK"]
    assert (
        rows[-1]["error"].startswith("InterruptedError")
        and rows[-2]["kind"] == "cancel"
    )
    for case in ("empty", "focus"):
        rows = events("probe", case)
        pairs = [x for x in rows if x["kind"] == "pair"]
        assert len(pairs) == 3 and rows[-1]["calls"] == 0
        for pair in pairs:
            a, b = pair["answers"]
            assert pair["same_commit"] and a["commit"] == b["commit"]
            assert a["text"] == b["text"] == "Yes"
            assert a["additional_vision_calls"] == b["additional_vision_calls"] == 0
