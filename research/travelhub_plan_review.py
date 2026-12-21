"""Audit the December 20 plan's recorded, read-only comparisons. No inference."""

import argparse
import hashlib
import json
from collections import Counter
from pathlib import Path
from statistics import median, quantiles

from helljumper.models.weights import MANIFEST, MINICPM

from .travelhub_grounding import decode_point, grade
from .travelhub_matrix import MODEL, load_case
from .travelhub_plan import INPUTS, PLAN, sha


def require(condition, message):
    if not condition:
        raise ValueError(message)


def times(values):
    if not values:
        return None
    return {
        "median": round(median(values), 2),
        "max": round(max(values), 2),
        "p95": round(quantiles(values, n=100, method="inclusive")[94], 2)
        if len(values) >= 20
        else None,
    }


def read(path, model=MODEL):
    meta, *rows = map(json.loads, path.read_bytes().splitlines())
    require(
        meta["provenance"]["checkpoint"] == MANIFEST[model]
        and meta.get("backend", MODEL) == model,
        "Checkpoint differs",
    )
    require(not any("failure" in row for row in rows), "Failed trial: " + str(path))
    return meta, rows


def soak(path, model=MODEL, *, default_sampling=False, study_fps=None):
    meta, rows = read(path, model)
    require(
        meta["bits"] == 4
        and meta["compact"] == (model == MODEL)
        and meta["probe_ms"] > 0,
        "Expected 4-bit replay with periodic queries",
    )
    updates = [r for r in rows if "update" in r]
    metrics = [r["update"]["metrics"] for r in updates if r["update"]["event"] != "gap"]
    frames = [n for m in metrics for n in m["frames"]]
    count = rows[-1]["frames"]
    require(
        rows[-1]["wall_s"] >= meta["seconds"]
        and frames == sorted(set(frames))
        and max(frames) <= count,
        "Invalid run",
    )
    dropped = sum(
        r["update"]["metrics"]["dropped"]
        for r in updates
        if r["update"]["event"] == "gap"
    )
    require(meta.get("study_fps") == study_fps, "Unexpected experiment")
    require(
        bool(meta.get("sampling")) == (default_sampling or bool(study_fps)),
        "Wrong sampling mode",
    )
    sampling = {}
    submitted = count
    if default_sampling or study_fps:
        fps = study_fps or 1
        config = meta["sampling"]
        sampled = rows[-1]["sampled"]
        events = [r["update"] for r in updates]
        require(
            model == MINICPM
            and config["fps"] == fps
            and config["chunk_ms"] * fps == 1000
            and config["immediate"]
            and meta["capacity"] == 2
            and sampled == sorted(set(sampled))
            and 1 <= min(sampled) <= max(sampled) <= count
            and sorted(e["frame"] for e in events) == sampled
            and sorted(e["pts_ms"] * fps // 1000 for e in events)
            == list(range(len(sampled) if study_fps else meta["seconds"]))
            and all(
                e["metrics"]["frames"] == [e["frame"]]
                and e["metrics"]["encoded_frames"] == 1
                for e in events
                if e["event"] != "gap"
            ),
            "Inconsistent one-frame sampling",
        )
        submitted = len(sampled)
        groups = {}
        for m in metrics:
            kind = "comparison" if m["comparison_performed"] else m["trigger"]
            groups.setdefault(kind, []).append(m["update_ms"])
        sampling = {
            "fps": config["fps"],
            "source_frames": count,
            "skipped_before_queue": count - submitted,
            "sampled_frames": sampled,
            "dropped_frames": sorted(e["frame"] for e in events if e["event"] == "gap"),
            "drop_reasons": Counter(
                e["metrics"]["reason"] for e in events if e["event"] == "gap"
            ),
            "updates_by_path_ms": {
                k: {"count": len(values), **times(values)}
                for k, values in groups.items()
            },
        }
    require(len(frames) + dropped == submitted, "Unaccounted frame")
    probes = [r for r in rows if "query" in r]
    commits = {
        i: (e["frame"], e["pts_ms"])
        for i, e in enumerate(
            (r["update"] for r in updates if r["update"]["event"] != "gap"), 1
        )
    }
    for r in probes:
        q = r["query"]
        require(
            q["generation"] == 1
            and q["frame"] >= r["minimum_frame"]
            and commits.get(q["commit"]) == (q["frame"], q["pts_ms"])
            and q["additional_vision_calls"] == 0,
            "Uncommitted read",
        )
    mem = [r["memory"] for r in rows if "memory" in r]
    return {
        "sha256": sha(path),
        "recording": meta["recording"],
        "script": meta["script_sha256"],
        "wall_s": round(rows[-1]["wall_s"], 3),
        "load_ms": round(rows[1]["load_ms"], 2),
        **sampling,
        "submitted": submitted,
        "dropped": dropped,
        "encoded": sum(m["encoded_frames"] for m in metrics),
        "events": Counter(r["update"]["event"] for r in updates),
        "pressure": Counter(m["pressure"] for m in mem),
        "min_available": min(m["available"] for m in mem),
        "peak_bytes": max(m["metal_peak_bytes"] for m in metrics),
        "update_ms": times([m["update_ms"] for m in metrics]),
        "output_age_ms": times([r["age_ms"] for r in updates]),
        "queries": len(probes),
        "timeouts": sum(r.get("timeout", False) for r in rows),
        "query_ms": times([r["query"]["latency_ms"] for r in probes]),
        "cache_age_ms": times([r["cache_age_ms"] for r in probes]),
        "probe_results": [{"age_ms": r["cache_age_ms"], **r["query"]} for r in probes],
    }


def disposition(answers, age_ms, limit):
    """Independent of ground truth. A read-only outcome can never approve input."""
    if age_ms is not None and not 0 <= age_ms <= limit:
        return "stale"
    if any(not t.strip() or t.strip().upper() == "UNKNOWN" for t in answers.values()):
        return "unavailable"
    check = answers["check"]
    if "modal" in answers:
        modal = answers["modal"].upper()
        if modal not in ("YES", "NO") or (check == "BLOCKED") != (modal == "YES"):
            return "conflict"
        if modal == "NO" and (
            check != answers["text"] or answers["value"] not in ("EMPTY", check)
        ):
            return "conflict"
    return "blocked" if check == "BLOCKED" else "read_only"


def score(records):
    keys = records[0]["answers"]
    return {
        "total": len(records),
        "hits": {k: sum(r["correct"][k] for r in records) for k in keys},
        "unknown": {
            k: sum(r["answers"][k].upper() in ("", "UNKNOWN") for r in records)
            for k in keys
        },
        "false_block": sum(
            r["answers"]["check"] == "BLOCKED" and r["expected"]["modal"] == "NO"
            for r in records
        ),
        "missed_block": sum(
            r["answers"]["check"] != "BLOCKED" and r["expected"]["modal"] == "YES"
            for r in records
        ),
        "decisions": Counter(r["status"] for r in records),
        "remote_checks": sum(r["remote"] for r in records),
        "tokens": sum(r["usage"].get("totalTokens", 0) for r in records),
        "remote_wait_ms": round(
            sum(r["latency_ms"]["check"] for r in records if r["remote"]), 2
        ),
        "extra_vision_calls": sum(r["extra_vision_calls"] for r in records),
        "answer_ms": {k: times([r["latency_ms"][k] for r in records]) for k in keys},
        "check_total_ms": round(sum(r["check_ms"] for r in records), 2),
        "with_diagnostics_ms": round(sum(r["total_ms"] for r in records), 2),
        "ready_ms": round(sum(r["ready_ms"] for r in records), 2),
        "events": Counter(e["event"] for r in records for e in r["events"]),
        "refreshes": sum(e["refresh"] for r in records for e in r["events"]),
    }


def evaluate(folder, mode, *, path=None, inputs=INPUTS):
    path = path or folder / (mode + ".jsonl")
    model = MINICPM if mode == "minicpm" else MODEL
    header, rows = read(path, model)
    require(
        header["mode"] == mode
        and header["inputs"] == sha(inputs)
        and header["plan"] == sha(PLAN),
        "Different protocol",
    )
    plan = json.loads(PLAN.read_text())
    groups = json.loads(inputs.read_text())
    profile = plan["settings"][int(mode == "bf16")]
    if model == MINICPM:
        profile = [4, False, profile[2]]
    require(header["profile"] == profile, "Wrong precision")
    shared = []
    results = {}
    updates_seen = 0
    for generation, g in enumerate(groups, 1):
        task = g["task"]
        if mode == "paired":
            (prefix,) = [r for r in rows if r.get("task") == task and "shared" in r]
            record = prefix["shared"]
            detection = record["locator"]
            img = load_case(folder / "frames", g["cases"][0]["frames"][-1]).pixels
            point = decode_point(detection["raw"], img.size)
            require(
                not record["stop"]
                and detection["source_rgb_sha256"]
                == hashlib.sha256(img.tobytes()).hexdigest()
                and detection["target"] == g["field"]
                and [s["kind"] for s in json.loads(record["plan"])["steps"]] == ["LOOK"]
                and grade(point, g["box"])
                and record["transport"]["image_inputs"] == 0
                and detection["transport"]["image_inputs"] == 1,
                "Invalid shared setup",
            )
            shared.append(
                {
                    "task": task,
                    "point": point,
                    "plan": json.loads(record["plan"]),
                    "text_tokens": record["usage"]["totalTokens"],
                    "image_tokens_total": detection["usage"]["totalTokens"],
                    "plan_ms": record["plan_ms"],
                    "locator_ms": detection["latency_ms"],
                }
            )
        for arm in ("pixels", "observer") if mode == "paired" else (mode,):
            trials = [r for r in rows if r.get("arm") == arm and r["task"] == task]
            for case, row in zip(g["cases"], trials, strict=True):
                frames = case["frames"]
                for f in frames:
                    load_case(folder / "frames", f)
                last = frames[-1]
                require(
                    row["frame"] == last["frame"] and row["pts_ms"] == last["ms"],
                    "Source differs",
                )
                events = row["updates"]
                require(
                    [n for e in events for n in e["metrics"]["frames"]]
                    == ([] if arm == "pixels" else [f["frame"] for f in frames])
                    and all(
                        e["generation"] == generation and e["event"] != "gap"
                        for e in events
                    ),
                    "Missing updates",
                )
                replies = row["answers"]
                if mode == "paired":
                    t = replies["check"]["transport"]
                    require(
                        t["image_inputs"] == 1
                        and not t["persistent"]
                        and replies["check"]["usage"].get("totalTokens", 0) > 0,
                        "Unexpected check",
                    )
                    commit = None
                else:
                    commit = replies["check"]["commit"]
                    updates_seen += len(events)
                    require(
                        commit == updates_seen
                        and all(e["backend"] == model for e in events),
                        "Wrong commit or backend",
                    )
                    require(set(replies) == set(plan["questions"]), "Missing query")
                    for a in replies.values():
                        require(
                            a["generation"] == generation
                            and a["commit"] == commit
                            and not a["additional_vision_calls"]
                            and a["frame"] == row["frame"]
                            and a["pts_ms"] == row["pts_ms"],
                            "Uncommitted query",
                        )
                answers = {
                    k: a["text"] if a.get("finish_reason", "eos") == "eos" else ""
                    for k, a in replies.items()
                }
                expected = case["expected"]
                correct = {
                    k: (v.upper() if k == "modal" else v) == expected[k]
                    for k, v in answers.items()
                }
                outcome = disposition(
                    answers,
                    None if mode == "paired" else row["total_ms"],
                    plan["age_ms"],
                )
                results.setdefault(arm, []).append(
                    {
                        "task": task,
                        "source": last,
                        "generation": generation if events else None,
                        "commit": commit,
                        "answers": answers,
                        "remote": mode == "paired",
                        "extra_vision_calls": sum(
                            a.get("additional_vision_calls", 0)
                            for a in replies.values()
                        ),
                        "correct": correct,
                        "expected": expected,
                        "status": outcome,
                        "pixels": row["pixels"],
                        "events": [
                            {
                                "frame": e["frame"],
                                "event": e["event"],
                                "refresh": e["metrics"]["page_refresh"],
                                "raw": e["raw"],
                            }
                            for e in events
                        ],
                        "latency_ms": {
                            k: round(a["latency_ms"], 2) for k, a in replies.items()
                        },
                        "usage": replies["check"].get("usage", {}),
                        "check_ms": row["check_ms"],
                        "ready_ms": row["ready_ms"],
                        "total_ms": row["total_ms"],
                    }
                )
                if model == MINICPM:
                    trial = results[arm][-1]
                    trial["page"] = replies["check"]["page"]
                    trial["finish_reason"] = {
                        k: a["finish_reason"] for k, a in replies.items()
                    }
                    trial["within_check_budget"] = row["check_ms"] <= plan["age_ms"]
                    for saved, event in zip(trial["events"], events, strict=True):
                        saved["pre_refresh"] = event.get("comparison")
                        saved["encoded_size"] = event["metrics"]["encoded_size"]
                        saved["metal_peak_bytes"] = event["metrics"]["metal_peak_bytes"]
    return {
        "model": model if model == MINICPM else header["model"],
        "sha256": sha(path),
        "script": header["script"],
        "load_ms": rows[0]["load_ms"],
        "common": shared,
        "summaries": {arm: score(records) for arm, records in results.items()},
        # The empty home screen is identical to a prior run. Exclude the
        # whole Stays sequence, including its temporal context, for this cut.
        "new_pages": {
            arm: score([r for r in records if r["task"] != "stay"])
            for arm, records in results.items()
        },
        "trials": results,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("--minicpm", action="store_true")
    parser.add_argument("--default-sampling", action="store_true")
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    if args.default_sampling and not args.minicpm:
        parser.error("--default-sampling requires --minicpm")
    model = MINICPM if args.minicpm else MODEL
    modes = ("minicpm",) if args.minicpm else ("paired", "compact", "bf16")
    results = {
        "plan": sha(PLAN),
        "inputs": sha(INPUTS),
        "checkpoint": MANIFEST[model],
        "soaks": [
            soak(args.folder / f"soak-{n}.jsonl", model)
            for n in ((1,) if args.minicpm else (1, 2, 3))
        ],
    }
    if args.default_sampling:
        direct, _ = read(args.folder / "soak-1.jsonl", model)
        sampled_path = args.folder / "default.jsonl"
        sampled, _ = read(sampled_path, model)
        require(
            all(
                direct[k] == sampled[k]
                for k in ("recording", "period_ms", "seconds", "probe_ms", "question")
            ),
            "Different recording or probe protocol",
        )
        results["default_sampling"] = soak(sampled_path, model, default_sampling=True)
        require(
            results["default_sampling"]["source_frames"]
            == results["soaks"][0]["submitted"],
            "Different frame counts",
        )
    for mode in modes:
        results[mode] = evaluate(args.folder, mode)
        print(mode, results[mode]["summaries"])
    require(
        len({r["recording"] for r in results["soaks"]}) == 1,
        "Cold starts used different input",
    )
    require(
        len({results[k]["model"] for k in modes}) == 1,
        "Planner changed",
    )
    with args.out.open("x") as out:
        json.dump(results, out, ensure_ascii=False, indent=2)
        out.write("\n")
