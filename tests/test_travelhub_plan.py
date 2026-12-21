"""Integrity and scoring checks on recorded inputs. No execution or model emulation."""

import itertools
import json
from pathlib import Path

from research.travelhub_plan_review import INPUTS, PLAN, disposition, score, sha

REPORT = Path("benchmarks/integration/travelhub-plan-2026-12-21.json")


def test_plan_inputs_have_independent_sequences():
    groups = json.loads(INPUTS.read_bytes())
    seen = set()
    for group in groups:
        frames = [f for c in group["cases"] for f in c["frames"]]
        assert [f["frame"] for f in frames] == list(range(1, len(frames) + 1))
        assert all(a["ms"] < b["ms"] for a, b in itertools.pairwise(frames))
        hashes = {f["sha256"] for f in frames}
        assert not hashes.intersection(seen)
        seen.update(hashes)


def test_benchmark_scoring_and_stale_read_rejection():
    report = json.loads(REPORT.read_bytes())
    assert report["inputs"] == sha(INPUTS) and report["plan"] == sha(PLAN)
    limit = json.loads(PLAN.read_bytes())["age_ms"]
    for key in ("paired", "compact", "bf16"):
        for arm, rows in report[key]["trials"].items():
            assert score(rows) == report[key]["summaries"][arm]
            if key != "paired":
                for r in rows:
                    assert disposition(r["answers"], limit + 1, limit) == "stale"
                    assert disposition(r["answers"], -1, limit) == "stale"


def test_minicpm_report_matches_frozen_inputs_and_scoring():
    from helljumper.models.weights import MANIFEST, MINICPM

    report = json.loads(
        REPORT.with_name("travelhub-minicpm-2026-12-21.json").read_bytes()
    )
    baseline = json.loads(REPORT.read_bytes())
    assert report["plan"] == baseline["plan"] == sha(PLAN)
    assert report["inputs"] == baseline["inputs"] == sha(INPUTS)
    assert report["checkpoint"] == MANIFEST[MINICPM]
    run = report["minicpm"]
    rows = run["trials"]["minicpm"]
    assert run["model"] == MINICPM
    assert score(rows) == run["summaries"]["minicpm"]
    assert (
        score([r for r in rows if r["task"] != "stay"]) == run["new_pages"]["minicpm"]
    )
    limit = json.loads(PLAN.read_bytes())["age_ms"]
    cases = [
        (generation, group["task"], case)
        for generation, group in enumerate(json.loads(INPUTS.read_bytes()), 1)
        for case in group["cases"]
    ]
    commits = 0
    for row, (generation, task, case) in zip(rows, cases, strict=True):
        commits += len(row["events"])
        assert (row["task"], row["generation"], row["commit"]) == (
            task,
            generation,
            commits,
        )
        assert row["source"] == case["frames"][-1]
        assert row["expected"] == case["expected"]
        assert not row["remote"] and row["extra_vision_calls"] == 0
        assert set(row["finish_reason"]) == set(case["expected"])
        assert set(row["finish_reason"].values()) == {"eos"}
        assert row["within_check_budget"] == (row["check_ms"] <= limit)
        assert row["status"] == disposition(row["answers"], row["total_ms"], limit)
        for key, expected in case["expected"].items():
            answer = row["answers"][key]
            assert row["correct"][key] == (
                (answer.upper() if key == "modal" else answer) == expected
            )
        for event in row["events"]:
            if event["refresh"]:
                assert event["pre_refresh"]["scope"] == "pre_refresh_candidate"
    for replay in report["soaks"]:
        assert replay["recording"] == baseline["soaks"][0]["recording"]
        assert replay["submitted"] == baseline["soaks"][0]["submitted"]
        assert replay["encoded"] + replay["dropped"] == replay["submitted"]
        assert replay["queries"] + replay["timeouts"] == baseline["soaks"][0]["queries"]


def test_minicpm_default_sampling_accounts_for_every_source_frame():
    report = json.loads(
        REPORT.with_name("travelhub-minicpm-2026-12-21.json").read_bytes()
    )
    (direct,) = report["soaks"]
    replay = report["default_sampling"]
    assert replay["recording"] == direct["recording"]
    assert replay["source_frames"] == direct["submitted"]
    assert (
        replay["submitted"] + replay["skipped_before_queue"] == replay["source_frames"]
    )
    assert replay["fps"] == 1
    assert replay["submitted"] == len(set(replay["sampled_frames"]))
    assert set(replay["dropped_frames"]) <= set(replay["sampled_frames"])
    assert replay["dropped"] == len(set(replay["dropped_frames"]))
    assert replay["dropped"] == sum(replay["drop_reasons"].values())
    assert replay["encoded"] + replay["dropped"] == replay["submitted"]
    assert (
        sum(g["count"] for g in replay["updates_by_path_ms"].values())
        == replay["encoded"]
    )
    assert (
        replay["queries"] + replay["timeouts"] == direct["queries"] + direct["timeouts"]
    )
    assert all(
        q["frame"] in replay["sampled_frames"]
        and q["frame"] not in replay["dropped_frames"]
        and q["additional_vision_calls"] == 0
        for q in replay["probe_results"]
    )
