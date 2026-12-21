"""Check provenance, outcomes and timing arithmetic of the archived Chrome runs."""

import hashlib
import json
from pathlib import Path

from research.live_unseen import schedule
from research.prestart_holdout import CASES, PRIOR

ROOT = Path("benchmarks/integration/prestart-holdout-2026-12-21")


def read(path):
    return [json.loads(line) for line in path.read_text().splitlines()]


def test_holdout_provenance_and_sessions():
    prior = read(PRIOR)[0]
    old_paths = {
        t["path"]
        for name in (
            "live_unseen",
            "continuous_tasks",
            "batch_tasks",
            "speed_tasks",
            "reuse_tasks",
            "prestart_tasks",
        )
        for t in json.loads((CASES.parent / f"{name}.json").read_text())
    }
    tasks = schedule(CASES)
    paths = {t["path"] for t in tasks.values()}
    assert len(paths) == 6 and paths.isdisjoint(old_paths)
    seen = set()
    measured = {}
    for p in sorted(ROOT.glob("*/*.jsonl")):
        cfg, loaded, *events, end = read(p)
        assert loaded["kind"] == "loaded"
        task = tasks[p.stem]
        assert cfg["run"] == p.stem and cfg["task"] == task["key"]
        assert (
            cfg["sha256"][CASES.name] == hashlib.sha256(CASES.read_bytes()).hexdigest()
        )
        for name, digest in prior["sha256"].items():
            if name.endswith((".py", ".js")):
                assert cfg["sha256"][name] == digest
        for key in (
            "speed_files",
            "batch_files",
            "region",
            "revision",
            "rules",
            "persistent",
            "model",
            "arm",
            "parallel_final",
            "max_steps",
            "require_delta_for_refresh",
        ):
            assert cfg[key] == prior[key]
        assert cfg["prestart"] == p.stem.endswith("-B")
        if not events:
            assert p.parent.name == "main" and p.stem in {"05-B", "06-A"}
            assert end["calls"] == end["received"] == 0 and end["elapsed"] is None
            continue
        assert p.stem not in measured and events[0]["kind"] == "begin"
        assert abs((end["ns"] - events[0]["ns"]) / 1e9 - end["elapsed_wall"]) < 0.01
        measured[p.stem] = end
        prepared = [r for r in events if r["kind"] == "prepared"]
        assert len(prepared) == 2 * cfg["prestart"] and all(
            x["turns"] == 0 for x in prepared
        )
        calls = [r for r in events if r["kind"] == "decision"]
        assert len(calls) == end["calls"]
        ids = [r["transport"]["conversation"] for r in calls]
        assert len(set(ids[:-1])) == 1 and ids[-1] != ids[0] and seen.isdisjoint(ids)
        seen.update(ids)
        for r in calls:
            t = r["transport"]
            assert t["reported_model"] == "gpt-6.1-terra"
            assert "thread_id" not in t and "turn_id" not in t
        final = calls[-1]
        assert final["mode"] == "verify" and final["transport"]["session_turn"] == 1
        assert final["frame"] > max(
            r["frame"] for r in events if r["kind"] == "receipt"
        )
        if task["key"] == "reading":
            assert end["outcome"] == "failed" and final["reply"]["action"] == "WAIT"
        else:
            assert end["outcome"] == "confirmed" and final["reply"]["action"] == "DONE"
    assert list(measured) == list(tasks)
    assert len(seen) == 24 and sum(r["calls"] for r in measured.values()) == 34
    a, b = [
        sum(
            r["elapsed_wall"]
            for run, r in measured.items()
            if run.endswith(arm) and r["outcome"] == "confirmed"
        )
        for arm in "AB"
    ]
    assert (round(a, 2), round(b, 2), round(100 * (1 - b / a), 1)) == (
        115.29,
        89.47,
        22.4,
    )
