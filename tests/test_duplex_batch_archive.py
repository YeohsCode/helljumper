"""Audit recorded Chrome experiments. No inference or desktop actions run here."""

import hashlib
import json
from collections import Counter
from pathlib import Path

from helljumper.models.weights import MANIFEST, MINICPM

ROOT = Path("benchmarks/integration/duplex-batch-2026-12-21")
CASES = Path("research/batch_tasks.json")


def read(group, run):
    path = ROOT / group / (run + ".jsonl")
    return [json.loads(line) for line in path.read_text().splitlines()]


def check_stream(rows):
    config, end = rows[0], rows[-1]
    assert config["revision"] == MANIFEST[MINICPM]["revision"]
    assert config["arm"] == "duplex" and config["driver"] == "chrome"
    assert config["capacity"] == end["queue_capacity"] == 3
    (runtime,) = [r for r in rows if r["kind"] == "runtime"]
    assert runtime["force_listen_count"] == 0 and runtime["tensors"] > 0
    commit = questions = 0
    source = None
    for r in rows:
        if r["kind"] not in ("update", "followup"):
            continue
        assert r["kv_prefilled"] > r["kv_before"] and r["generated_ids"]
        assert r["audio_embeddings"] == 0 and r["generation"] == 1
        if r["discarded_turn"] or r["is_listen"]:
            assert r["response"] is None
        if r["kind"] == "update":
            commit += 1
            source = r
            assert r["vision_embeddings"] == 1 and r["frames"] == [r["frame"]]
        else:
            questions += 1
            assert (
                r["mode"] == "TEXT" and not r["vision_embeddings"] and not r["frames"]
            )
            assert source and r["frame"] >= r["minimum"]
            for key in ("frame", "pts_ms", "generation", "window"):
                assert source[key] == r[key]
        assert r["commit"] == commit
    assert end["processed"] == commit > 0 and end["text_units"] == questions


def test_duplex_trials():
    tasks = json.loads(CASES.read_text())
    schedule = [(t["key"], arm) for t in tasks for arm in t["order"]]
    frozen = read("main", "01-S")[0]
    assert (
        frozen["sha256"][CASES.name] == hashlib.sha256(CASES.read_bytes()).hexdigest()
    )
    counts = Counter()
    for n, (task, arm) in enumerate(schedule, 1):
        run = f"{n:02d}-{arm}"
        rows = read("main", run)
        cfg, end = rows[0], rows[-1]
        check_stream(rows)
        assert cfg["task"] == task and cfg["max_steps"] == (1 if arm == "S" else 2)
        for key in ("sha256", "batch_files", "duplex_files", "instruction"):
            assert cfg[key] == frozen[key]
        calls = [r for r in rows if r["kind"] == "decision"]
        assert len(calls) == end["calls"]
        plans = [c["transport"] for c in calls if c["mode"] == "plan"]
        assert len({p["conversation"] for p in plans}) == 1
        for c in calls:
            t = c["transport"]
            assert t["reported_model"] == "gpt-6.1-terra" and t["image_inputs"] == 1
        receipts = [r for r in rows if r["kind"] == "receipt"]
        checks = [r for r in rows if r["kind"] == "effect"]
        assert len(receipts) == len(checks) == len(end["wakes"])
        for ack, effect in zip(receipts, checks, strict=True):
            assert ack["id"] == effect["id"] and ack["frame"] < effect["minimum"]
            assert effect["status"] == "timeout"
        updates = {r["commit"]: r for r in rows if r["kind"] == "update"}
        for r in rows:
            if r["kind"] == "step":
                assert r["index"] == 0
            if r["kind"] == "followup":
                assert r["discarded_turn"] and r["unmarked_text"] is not None
                source = updates[r["commit"]]
                assert r["index"] == 0
                assert r["ns"] - source["callback_ns"] > 2_500_000_000
                counts["late"] += r["expired"]
            if r["kind"] == "update":
                assert r["response"] is None
        counts.update(r["kind"] for r in rows)
        counts[arm] += len(calls)
        if end["outcome"] == "confirmed":
            assert (
                calls[-1]["mode"] == "verify" and calls[-1]["reply"]["action"] == "DONE"
            )
            assert calls[-1]["transport"]["conversation"] != plans[0]["conversation"]
            assert calls[-1]["frame"] > receipts[-1]["frame"]
            counts["done_" + arm] += 1
        else:
            assert run in ("06-S", "07-S") and len(receipts) == 1
            repeat = read("repeat3", run)
            check_stream(repeat)
            assert repeat[-1]["outcome"] == "confirmed"
            assert repeat[0]["duplex_files"] == cfg["duplex_files"]
            assert repeat[0]["batch_files"] == cfg["batch_files"]
            assert repeat[0]["sha256"] == cfg["sha256"]
    assert (counts["S"], counts["M"], counts["done_S"], counts["done_M"]) == (
        9,
        14,
        2,
        4,
    )
    assert (counts["update"], counts["effect"], counts["discard"]) == (154, 15, 4)
    assert (counts["followup"], counts["late"], counts["incomplete"]) == (10, 8, 2)


def test_empty_field_checks_have_no_usable_answer():
    reasons = Counter()
    for group in ("final-empty", "final-focus"):
        rows = read(group, "01-S")
        check_stream(rows)
        assert rows[-1]["calls"] == 0
        pairs = [r for r in rows if r["kind"] == "pair"]
        assert len(pairs) == 3
        for pair in pairs:
            a, b = pair["answers"]
            assert a["commit"] == b["commit"] and not a["text"] and not b["text"]
            reasons.update([a["finish_reason"], b["finish_reason"]])
    assert reasons == {"listen": 9, "unmarked": 3}
