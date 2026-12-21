"""Validate recorded measurements only, without running Chrome or inference."""

import itertools
import json
from pathlib import Path
from statistics import median

from helljumper.harness.visual_batch import OutsideTarget, parse

ROOT = Path("benchmarks/integration/terra-prompt-2026-12-21")


def rows(name):
    return [
        json.loads(line) for line in (ROOT / (name + ".jsonl")).read_text().splitlines()
    ]


def test_caret_observation():
    for condition in ("empty", "focused"):
        data = rows("chrome-" + condition)
        end = data[-1]
        assert end["kind"] == "quiet_end" and end["complete_discarded"] == 0
        (baseline,) = [x for x in data if x["kind"] == "baseline"]
        updates = [
            x for x in data if x["kind"] == "update" and x["frame"] > baseline["frame"]
        ]
        deltas = [x for x in data if x["kind"] == "delta"]
        assert len(updates) == 23 and end["calls"] == 0
        if condition == "empty":
            assert not deltas and not any(x["refresh"] for x in updates)
        else:
            assert sum(x["refresh"] for x in updates) == 21
            assert len(deltas) == 24 and len({tuple(x["bbox"]) for x in deltas}) == 1
            assert (
                median(b["pts_ms"] - a["pts_ms"] for a, b in itertools.pairwise(deltas))
                == 503
            )


def test_prompt_comparisons():
    cfg, *data = rows("terra")
    assert cfg["order"] == "ABBAABBA"
    assert len(data) == 18
    for first, repeat in zip(data[:16:2], data[1:16:2], strict=True):
        assert first["trial"] == repeat["trial"]
        assert (first["turn"], repeat["turn"]) == (1, 2)
        assert first["arm"] == repeat["arm"] == cfg["order"][first["trial"]]
        assert first["visual"] and repeat["visual"]
        control = next(x for x in data if not x["visual"] and x["arm"] == first["arm"])
        assert first["usage"]["inputTokens"] - control["usage"]["inputTokens"] == 913
    for experiment in ("terra", "units"):
        config, *results = rows(experiment)
        for r in results:
            assert r["model"] == "gpt-6.1-terra"
            assert r["timings_ms"]["first_delta"] <= r["elapsed_ms"]
            if not r["visual"]:
                continue
            assert r["arm"] == config["order"][r["trial"]]
            try:
                parse(json.dumps(r["reply"]), 2, "chargebacks", None)
            except OutsideTarget as exc:
                assert r["parse_error"] == str(exc)
            else:
                assert r["parse_error"] is None
