"""Compare one planner-only episode and one hybrid episode, without screenshot data."""

import argparse
import json
from collections import Counter
from pathlib import Path
from statistics import median

from .compare import compare, read_run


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
        "episode": episode,
        "latency_ms": latencies,
        "median_latency_ms": median(latencies) if latencies else None,
        "proposals": [c["action"] for c in calls],
        "executed": [
            op["action_type"] if isinstance(op, dict) else op for op in executed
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
        {k: v for k, v in config.items() if k not in ("mode", "event", "observer")},
        details,
    )


def paired(root, task):
    left, config, planner = summarize(root / "planner", task, "planner")
    right, other, hybrid = summarize(root / "hybrid", task, "hybrid")
    if config != other:
        raise ValueError("Decision configuration differs")
    return {
        "task": task,
        "config": config,
        "comparison": compare([task], left, right),
        "planner": planner,
        "hybrid": hybrid,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("root", type=Path)
    parser.add_argument("--task", required=True)
    args = parser.parse_args()
    print(json.dumps(paired(args.root, args.task), indent=2))
