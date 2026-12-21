"""Check archived MiniCPM experiments, not model capability or live UI behavior."""

import json
from pathlib import Path

from helljumper.models.page_policy import comparison_question
from helljumper.models.weights import MANIFEST, MINICPM
from research.minicpm_study import SOURCES
from research.travelhub_plan import PLAN, sha
from research.travelhub_plan_review import score

REPORT = Path("benchmarks/integration/minicpm-stages-2026-12-21.json")


def test_comparison_changes_only_the_answer_format():
    original = comparison_question(1200, 2310)
    assert original.replace(
        "Start with YES or NO, then briefly describe the visible difference.",
        "Return only YES or NO.",
    ) == comparison_question(1200, 2310, brief=True)
    assert "B的详情变了吗?" in comparison_question(1200, 2310, "B的详情变了吗?")


def test_recorded_replays_account_for_samples_and_queries():
    report = json.loads(REPORT.read_bytes())
    assert report["provenance"]["checkpoint"] == MANIFEST[MINICPM]
    assert set(report["replays"]) == {"london-1", "london-2", "tokyo-1"}
    for name, pair in report["replays"].items():
        assert pair["full"]["sampled_frames"] == pair["brief"]["sampled_frames"]
        assert pair["full"]["recording"] == pair["brief"]["recording"]
        for row in pair.values():
            assert row["fps"] == int(name.split("-")[1])
            assert (
                row["source_frames"] == row["submitted"] + row["skipped_before_queue"]
            )
            assert row["submitted"] == len(set(row["sampled_frames"]))
            assert row["dropped"] == len(set(row["dropped_frames"]))
            assert set(row["dropped_frames"]) <= set(row["sampled_frames"])
            assert row["encoded"] + row["dropped"] == row["submitted"]
            assert row["queries"] + row["timeouts"] + row["missed_probes"] == (
                4 if name.startswith("tokyo") else 3
            )
            for key in ("preprocess", "vision", "prefill", "queue", "update"):
                assert row["stages_ms"][key]["n"] == row["encoded"]
            for read in row["probe_results"]:
                assert read["frame"] in row["sampled_frames"]
                assert read["frame"] not in row["dropped_frames"]
                assert read["additional_vision_calls"] == 0


def test_semantic_audit_uses_fixed_labels_and_real_commits():
    report = json.loads(REPORT.read_bytes())
    assert report["plan"] == sha(PLAN)
    seen = set()
    for source, (inputs, _) in SOURCES.items():
        groups = json.loads(inputs.read_bytes())
        cases = [
            (gen, g["task"], c) for gen, g in enumerate(groups, 1) for c in g["cases"]
        ]
        hashes = [f["sha256"] for _, _, c in cases for f in c["frames"]]
        if source == "pages":
            assert len(hashes) == len(set(hashes))
        assert not seen.intersection(hashes)
        seen.update(hashes)
        for variant in ("brief", "full"):
            run = report["semantics"][source][variant]
            assert run["inputs"] == sha(inputs)
            assert score(run["trials"]) == run["summary"]
            commit = 0
            for row, (gen, task, case) in zip(run["trials"], cases, strict=True):
                commit += len(row["events"])
                assert row["source"] == case["frames"][-1]
                assert (row["generation"], row["task"], row["commit"]) == (
                    gen,
                    task,
                    commit,
                )
                assert not row["remote"] and row["extra_vision_calls"] == 0
                for key, expected in case["expected"].items():
                    reply = row["answers"][key]
                    assert row["correct"][key] == (
                        (reply.upper() if key == "modal" else reply) == expected
                    )
                for e in row["events"]:
                    if e["pre_refresh"]:
                        assert e["pre_refresh"]["scope"] == "pre_refresh_candidate"
                        if variant == "brief":
                            assert e["pre_refresh"]["answer"].upper() in {"YES", "NO"}


def test_report_illustrations_are_original_recorded_samples():
    import hashlib

    pair = json.loads(REPORT.read_bytes())["replays"]["tokyo-1"]
    for variant in pair.values():
        frames = {s["frame"]: s for s in variant["samples"]}
        assert frames[33]["sha256"] == frames[65]["sha256"]
        for n in (33, 132, 134):
            path = REPORT.parent / "minicpm-stages" / f"tokyo-{n}.jpg"
            assert not frames[n]["dropped"]
            assert hashlib.sha256(path.read_bytes()).hexdigest() == frames[n]["sha256"]
