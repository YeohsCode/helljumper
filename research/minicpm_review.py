"""Recompute the paired MiniCPM study from raw, real inference logs."""

import argparse
import json
from pathlib import Path

from helljumper.models.weights import MANIFEST, MINICPM

from . import minicpm_study, travelhub_plan, travelhub_soak
from .minicpm_study import SOURCES
from .travelhub_matrix import QUESTIONS, load_case
from .travelhub_plan import PLAN, sha
from .travelhub_plan_review import evaluate, read, require, soak, times


def stage_times(events):
    rows = [e["metrics"] for e in events if e["event"] != "gap"]
    groups = {}
    for m in rows:
        stages = m["stages_ms"]
        require(
            stages["vision"] > 0
            and stages["prefill"] > 0
            and ("compare" in stages) == m["comparison_performed"]
            and ("refresh" in stages) == m["page_refresh"]
            and ("report" in stages) == (m["trigger"] in ("initial", "change")),
            "Unexpected stages",
        )
        residual = m["update_ms"] - sum(stages.values())
        require(residual >= -0.001, "Overlapping timers")
        for key, value in (
            stages
            | {"other": residual, "queue": m["queue_ms"], "update": m["update_ms"]}
        ).items():
            groups.setdefault(key, []).append(value)
    return {
        k: {"n": len(v), "total": round(sum(v), 2), **times(v)}
        for k, v in groups.items()
    }


def replay(folder, runs, city, fps, variant):
    name = f"{city}-b-{fps}-{variant}"
    path = folder / (name + ".jsonl")
    header, rows = read(path, MINICPM)
    source = runs / "mac21" / (city + "-b")
    recording = source / "events.jsonl"
    require(
        header["recording"] == sha(recording)
        and header["question"] == QUESTIONS["text"]
        and header["brief_comparison"] == (variant == "brief")
        and header["script_sha256"] == sha(Path(travelhub_soak.__file__))
        and header["probe_ms"] == 10000,
        "Wrong recording or replay script",
    )
    original = [
        r
        for r in map(json.loads, recording.read_bytes().splitlines())
        if r["kind"] == "frame"
    ]
    slots = {}
    for f in original:
        load_case(source, f)
        slots.setdefault(f["ms"] * fps // 1000, f["frame"])
    report = soak(path, MINICPM, study_fps=fps)
    require(
        list(slots.values()) == report["sampled_frames"]
        and len(original) == report["source_frames"],
        "First frame of each slot must be submitted",
    )
    events = [r["update"] for r in rows if "update" in r]
    for e in events:
        require(
            e["pts_ms"] == original[e["frame"] - 1]["ms"]
            and e["backend"] == MINICPM
            and e["generation"] == 1,
            "Source or generation mismatch",
        )
    report.update(
        samples=[
            {
                "frame": n,
                "ms": original[n - 1]["ms"],
                "sha256": original[n - 1]["sha256"],
                "dropped": n in report["dropped_frames"],
            }
            for n in report["sampled_frames"]
        ],
        stages_ms=stage_times(events),
        stale_queries=sum(q["age_ms"] > 2500 for q in report["probe_results"]),
        missed_probes=(header["period_ms"] - 1) // header["probe_ms"]
        - report["queries"]
        - report["timeouts"],
        outputs=[
            {
                k: e[k]
                for k in ("frame", "pts_ms", "event", "raw", "comparison")
                if k in e
            }
            for e in events
            if e["event"] == "Observe" or "comparison" in e
        ],
    )
    return report


def semantic(folder, runs, source, variant):
    inputs, location = SOURCES[source]
    path = folder / f"{source}-{variant}.jsonl"
    header, rows = read(path, MINICPM)
    require(
        header["brief_comparison"] == (variant == "brief")
        and header["script"] == sha(Path(minicpm_study.__file__))
        and header["runner"] == sha(Path(travelhub_plan.__file__))
        and header["profiler"] == sha(Path(travelhub_soak.__file__)),
        "Wrong study script",
    )
    result = evaluate(runs / location, "minicpm", path=path, inputs=inputs)
    trials = result["trials"]["minicpm"]
    events = [e for r in rows if "updates" in r for e in r["updates"]]
    return {
        "sha256": sha(path),
        "inputs": sha(inputs),
        "stages_ms": stage_times(events),
        "summary": result["summaries"]["minicpm"],
        "trials": trials,
        "check_in_time": sum(t["within_check_budget"] for t in trials),
        "correct_check_in_time": sum(
            t["within_check_budget"] and t["correct"]["check"] for t in trials
        ),
    }


def audit(folder, runs):
    replays = {}
    for city, fps in (("london", 1), ("london", 2), ("tokyo", 1)):
        replays[f"{city}-{fps}"] = {
            v: replay(folder, runs, city, fps, v) for v in ("full", "brief")
        }
    checks = {
        source: {v: semantic(folder, runs, source, v) for v in ("full", "brief")}
        for source in SOURCES
    }
    manifests = [
        read(p, MINICPM)[0]["provenance"] for p in sorted(folder.glob("*.jsonl"))
    ]
    require(
        all(
            m["source_sha256"] == manifests[0]["source_sha256"]
            and m["packages"] == manifests[0]["packages"]
            for m in manifests
        ),
        "Mixed code or versions",
    )
    return {
        "provenance": manifests[0],
        "checkpoint_revision": MANIFEST[MINICPM]["revision"],
        "scripts": {
            module.__name__: sha(Path(module.__file__))
            for module in (travelhub_soak, travelhub_plan, minicpm_study)
        },
        "plan": sha(PLAN),
        "replays": replays,
        "semantics": checks,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("--runs", type=Path, default=Path("runs"))
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    data = audit(args.folder, args.runs)
    with args.out.open("x") as out:
        json.dump(data, out, indent=2, ensure_ascii=False)
        out.write("\n")
