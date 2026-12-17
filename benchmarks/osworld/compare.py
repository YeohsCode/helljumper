"""Pair scored episodes by task and report interface differences."""

import argparse
import json
import math
from pathlib import Path
from statistics import median

ROOT = Path(__file__).parent


def read_run(path, tasks):
    run = json.loads(path.read_text())
    if run["release"] != "osworld-v2.1" or not run["system"]:
        raise ValueError("Missing system or incorrect release")
    rows = {}
    for item in run["episodes"]:
        key = item["task_id"]
        if key not in tasks or key in rows:
            raise ValueError(f"Unexpected or duplicate task {key}")
        for field in (
            "snapshot",
            "instruction_sha256",
            "environment",
            "permissions",
            "budget",
        ):
            if not item[field]:
                raise ValueError(f"Missing {field} for {key}")
        seconds = item["elapsed_s"]
        if (
            type(seconds) not in (int, float)
            or not math.isfinite(seconds)
            or seconds <= 0
        ):
            raise ValueError(f"Invalid duration for {key}")
        if type(item["completed"]) is not bool or item["status"] not in (
            "evaluated",
            "timeout",
        ):
            raise ValueError(f"Invalid episode for {key}")
        if item["status"] == "timeout" and item["completed"]:
            raise ValueError(f"Timeout reported as success for {key}")
        if "score" in item:
            score = item["score"]
            if type(score) not in (float, int) or not 0 <= score <= 1:
                raise ValueError(f"Invalid official score for {key}")
        if item.get("completion_rule") == "full_score_within_budget" and item[
            "completed"
        ] != (item["status"] == "evaluated" and item["score"] == 1):
            raise ValueError(f"Inconsistent completion for {key}")
        rows[key] = item
    return run["system"], rows


def compare(tasks, first, second):
    left, right = first[1], second[1]
    if first[0] == second[0]:
        raise ValueError("Use distinct system labels")
    missing = {name: sorted(set(tasks) - rows.keys()) for name, rows in (first, second)}
    if any(missing.values()):
        return {"status": "incomplete", "missing": missing}
    interfaces = {}
    for key in tasks:
        if left[key].get("completion_rule") != right[key].get("completion_rule"):
            raise ValueError(f"Completion rules differ for {key}")
        for field in (
            "snapshot",
            "instruction_sha256",
            "environment",
            "permissions",
            "budget",
        ):
            a, b = left[key][field], right[key][field]
            if field == "environment" and isinstance(a, dict) and isinstance(b, dict):
                a, b = a.copy(), b.copy()
                pair = [a.pop("interface", None), b.pop("interface", None)]
                if pair[0] != pair[1]:
                    if not all(pair):
                        raise ValueError(f"Missing interface for {key}")
                    interfaces[key] = pair
            if a != b:
                raise ValueError(f"Conditions differ for {key}: {field}")
    both = [k for k in tasks if left[k]["completed"] and right[k]["completed"]]
    result = {
        "status": "paired",
        "interface_order": [first[0], second[0]],
        "different_interfaces": interfaces,
        "tasks": len(tasks),
        "joint_successes": both,
        "systems": {},
    }
    for name, rows in (first, second):
        result["systems"][name] = {
            "completion_rate": sum(r["completed"] for r in rows.values()) / len(tasks),
            "timeouts": sum(r["status"] == "timeout" for r in rows.values()),
            "all_elapsed_s": sum(r["elapsed_s"] for r in rows.values()),
            "joint_success_median_s": median(rows[k]["elapsed_s"] for k in both)
            if both
            else None,
        }
        if all("score" in r for r in rows.values()):
            result["systems"][name]["mean_evaluator_score"] = sum(
                r["score"] for r in rows.values()
            ) / len(tasks)
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("left", type=Path)
    parser.add_argument("right", type=Path)
    parser.add_argument("--suite", choices=("streaming", "all"), default="streaming")
    parser.add_argument("--task", help="Compare a single task in this suite")
    args = parser.parse_args()
    tasks = json.loads((ROOT / f"{args.suite}.json").read_text())["tasks"]
    if args.task:
        if args.task not in tasks:
            parser.error("Task is outside the selected suite")
        tasks = [args.task]
    result = compare(tasks, read_run(args.left, tasks), read_run(args.right, tasks))
    print(json.dumps(result, indent=2, ensure_ascii=False))
    if result["status"] != "paired":
        raise SystemExit(1)
