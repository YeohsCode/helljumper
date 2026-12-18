"""Compare planner-only and hybrid episodes without exporting screenshots or text."""

import argparse
import json
import math
from collections import Counter
from pathlib import Path
from statistics import median

from .compare import compare, read_run


def observer_stats(events, calls, episode):
    """Separate capture, inference and the subset of reports sent to the planner."""
    updates = [r for r in events if "update_ms" in r.get("metrics", {})]
    durations = sorted(r["metrics"]["update_ms"] for r in updates)
    reports = Counter(
        obs["source"] for call in calls for obs in call.get("observation_sources", [])
    )
    scopes = Counter(
        obs.get("scope", "current")
        for call in calls
        for obs in call.get("observation_sources", [])
    )
    sizes = Counter(
        "x".join(map(str, row["metrics"]["encoded_size"]))
        for row in updates
        if "encoded_size" in row["metrics"]
    )
    return {
        "updates": len(updates),
        "update_p95_ms": durations[math.ceil(0.95 * len(durations)) - 1]
        if durations
        else None,
        "encoded_sizes_by_update": sizes,
        "encoded_fps": round(
            sum(r["metrics"].get("encoded_frames", 0) for r in updates)
            / episode["elapsed_s"],
            3,
        ),
        "reports_sent": reports,
        "reports_sent_by_scope": scopes,
        "calls_with_spontaneous_reports": sum(
            any(
                obs["source"] == "spontaneous"
                for obs in c.get("observation_sources", [])
            )
            for c in calls
        ),
    }


def summarize(folder, task, mode):
    path = folder / "score" / "run.json"
    scored = read_run(path, [task])
    episode = scored[1][task]
    rows = [
        json.loads(line) for line in (folder / "agent.jsonl").read_text().splitlines()
    ]
    config, *events = rows
    if config["event"] != "configuration" or config["mode"] != mode:
        raise ValueError("Unexpected agent mode")
    if config["max_calls"] != episode["budget"]["decision_calls"]:
        raise ValueError("Call limit differs from host record")
    calls = [r for r in events if r["event"] == "decision"]
    if [r["call"] for r in calls] != list(range(1, len(calls) + 1)) or len(
        calls
    ) > config["max_calls"]:
        raise ValueError("Invalid decision sequence")
    if any(
        c["model"] != config["model"] or c["provider"] != config["provider"]
        for c in calls
    ):
        raise ValueError("Model changed during episode")
    actions = [
        json.loads(line)
        for line in (folder / "score" / task / "actions.jsonl").read_text().splitlines()
    ]
    executed = [r["action"] for r in actions if "action" in r]
    metrics = [r["metrics"] for r in events if "metrics" in r]
    latencies = [r["latency_ms"] for r in calls]
    token_fields = ["inputTokens", "cachedInputTokens", "outputTokens", "totalTokens"]
    usage = [c["usage"] for c in calls if c.get("usage")]
    details = {
        "provenance": config.get("provenance"),
        "observer_bits": config.get("observer_bits"),
        "episode": episode,
        "latency_ms": latencies,
        "median_latency_ms": median(latencies) if latencies else None,
        "proposals": [c["action"] for c in calls],
        "executed": [
            op["action_type"] if isinstance(op, dict) else op for op in executed
        ],
        "controller_roundtrip_ms": [
            round((row["returned_s"] - row["issued_s"]) * 1000)
            for row in actions
            if "action" in row and "returned_s" in row and "issued_s" in row
        ],
        "blocked": Counter(r["reason"] for r in events if r["event"] == "blocked"),
        "host_rejections": Counter(r["rejected"] for r in actions if "rejected" in r),
        "calls_with_token_counts": len(usage),
        "usage": {k: sum(u[k] for u in usage) for k in token_fields} if usage else None,
        "calls_with_observations": sum(c["observations"] > 0 for c in calls),
    }
    if calls and all("pts_ms" in c for c in calls):
        wakeups = {r["call"]: r for r in events if r["event"] == "wait_resume"}
        details["timeline"] = []
        for call in calls:
            entry = {
                k: call[k]
                for k in (
                    "call",
                    "frame",
                    "pts_ms",
                    "action",
                    "reply_frame",
                    "changed_during_call",
                    "observation_sources",
                )
            }
            if wake := wakeups.get(call["call"]):
                entry["resume"] = {k: wake[k] for k in ("reason", "frame", "wait_ms")}
            details["timeline"].append(entry)
    if mode == "hybrid":
        counts = {
            k: sum(m.get(k, 0) for m in metrics)
            for k in (
                "encoded_frames",
                "reused_frames",
                "dropped",
                "cache_hits",
                "page_refresh",
            )
        }
        skipped = sum(r["unsampled_frames"] for r in events if r["event"] == "sampling")
        details["observer"] = {
            "model": config.get("observer"),
            "unsampled_frames": skipped,
            **counts,
            **observer_stats(events, calls, episode),
            "events": Counter(r["event"] for r in events if "metrics" in r),
            "probes": Counter(r["status"] for r in events if r["event"] == "probe"),
            "probe_ms": [
                r["latency_ms"]
                for r in events
                if r["event"] == "probe" and "latency_ms" in r
            ],
            "unaccounted_at_stop": episode["frames"]
            - counts["encoded_frames"]
            - counts["reused_frames"]
            - counts["dropped"]
            - skipped,
        }
    return (
        scored,
        {
            k: v
            for k, v in config.items()
            if k not in ("mode", "event", "observer", "observer_bits", "provenance")
        },
        details,
    )


def paired(root, task, control=None):
    left, config, planner = summarize(root / "planner", task, "planner")
    right, other, hybrid = summarize(root / "hybrid", task, "hybrid")
    if config != other:
        raise ValueError("Decision configuration differs")
    result = {
        "task": task,
        "config": config,
        "comparison": compare([task], left, right),
        "planner": planner,
        "hybrid": hybrid,
    }
    if control:
        baseline, settings, details = summarize(control, task, "hybrid")
        if config != settings:
            raise ValueError("Control decision configuration differs")
        if baseline[0] == right[0]:
            raise ValueError("Select a different observer for the control")
        result["control_comparison"] = compare([task], baseline, right)
        result["control"] = details
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("root", type=Path)
    parser.add_argument("--task", required=True)
    parser.add_argument(
        "--control", type=Path, help="Second hybrid run with a different observer"
    )
    args = parser.parse_args()
    print(json.dumps(paired(args.root, args.task, args.control), indent=2))
