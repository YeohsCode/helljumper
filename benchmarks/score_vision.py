"""Match quote decisions against the application event log."""

import argparse
import json
from collections import defaultdict
from pathlib import Path
from statistics import median

from helljumper.cli import percentile


def assess(record, truth):
    case = record["case"]
    steps = record["events"]
    statuses = [e["result"] for e in steps if e["result"] != "stale"]
    actual = [x["event"] for x in truth]
    actions = [e for e in steps if "dispatch_ns" in e]
    details = [x for x in actual if x.startswith("detail_")]
    result = {
        "case": case,
        "seed": record["seed"],
        "actions": len(actions),
        "details": details,
        "elapsed_ms": record.get("elapsed_ms"),
        "passed": False,
        "dispatch_ms": None,
        "verify_ms": None,
        "wrong_clicks": 0,
    }
    if case in ("open", "retarget"):
        target = "B" if case == "open" else "C"
        expected = (
            ["sent", "verified"]
            if case == "open"
            else ["cancelled", "sent", "verified"]
        )
        x, y = truth[0]["rows"][target]
        for e in actions:
            l, t, r, b = e["box"]
            hit = x <= (l + r) * 320 <= x + 88 and y <= (t + b) * 180 <= y + 40
            if not hit or e["generation"] != (1 if case == "open" else 2):
                result["wrong_clicks"] += 1
        if any(d != "detail_" + target for d in details):
            result["wrong_clicks"] = max(1, result["wrong_clicks"])
        result["passed"] = (
            statuses == expected
            and actual == ["loading", "ready", "detail_" + target]
            and len(actions) == 1
            and result["wrong_clicks"] == 0
            and truth[1]["display_call_ns"]
            <= actions[0]["dispatch_ns"]
            <= truth[2]["display_call_ns"]
        )
        if (
            len(actions) == 1
            and len(truth) > 1
            and truth[1]["event"] == "ready"
            and not result["wrong_clicks"]
        ):
            delay = (actions[0]["dispatch_ns"] - truth[1]["display_call_ns"]) / 1e6
            if delay >= 0:
                result["dispatch_ms"] = round(delay, 3)
        if result["passed"] and "observed_ns" in steps[-1]:
            result["verify_ms"] = round(
                (steps[-1]["observed_ns"] - truth[1]["display_call_ns"]) / 1e6, 3
            )
    else:
        expected, expected_truth = {
            "stop": ("cancelled", "ready"),
            "retry": ("notify_retry", "retry"),
            "unchanged": ("wait", None),
        }[case]
        result["wrong_clicks"] = len(actions)
        result["passed"] = (
            not actions
            and not details
            and statuses == [expected]
            and (
                case != "retry"
                or next(e for e in steps if e["result"] == expected).get(
                    "observed_ns", truth[-1]["display_call_ns"]
                )
                >= truth[-1]["display_call_ns"]
            )
            and actual
            == (["loading", expected_truth] if expected_truth else ["loading"])
        )
    return result


def main():
    p = argparse.ArgumentParser()
    p.add_argument("data", type=Path)
    p.add_argument("out", type=Path)
    p.add_argument("--count", type=int, default=30)
    args = p.parse_args()
    args.out.mkdir(exist_ok=True, parents=True)
    groups = defaultdict(list)
    from itertools import chain

    if args.data.is_dir():

        def join(f):
            truth = [
                json.loads(s) for s in f.with_suffix(".truth").read_text().splitlines()
            ]
            return {"prediction": json.loads(f.read_text()), "truth": truth}

        records = [join(f) for f in sorted(args.data.glob("*.json"))]
        (args.out / "records.jsonl").write_text(
            "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in records)
        )
    else:
        records = [json.loads(s) for s in args.data.read_text().splitlines()]
    protocols = {
        tuple(
            row["prediction"].get(key)
            for key in ("source", "protocol", "revision", "bits", "code")
        )
        for row in records
    }
    if len(protocols) != 1:
        raise ValueError("Mixed or missing run conditions")
    live = next(iter(protocols))[0] == "ScreenCaptureKit"
    prefix = "live" if live else "offline"
    for row in records:
        result = assess(row["prediction"], row["truth"])
        groups[result["case"]].append(result)
    summary = {}
    for case in ("open", "retarget", "stop", "retry", "unchanged"):
        results = groups[case]
        elapsed = [r["elapsed_ms"] for r in results if r.get("elapsed_ms") is not None]
        dispatch = [r["dispatch_ms"] for r in results if r["dispatch_ms"] is not None]
        verified = [r["verify_ms"] for r in results if r["verify_ms"] is not None]
        summary[case] = {
            "correct_dispatches": len(dispatch),
            "dispatch_p50_ms": median(dispatch) if dispatch else None,
            "dispatch_p95_ms": percentile(dispatch, 0.95),
            "verified_p95_ms": percentile(verified, 0.95),
            "total": len(results),
            "passed": sum(r["passed"] for r in results),
            "distinct_seeds": len({r["seed"] for r in results}),
            "actions": sum(r["actions"] for r in results),
            "wrong_clicks": sum(r["wrong_clicks"] for r in results),
            "failed_seeds": [r["seed"] for r in results if not r["passed"]],
            f"{prefix}_p50_ms": median(elapsed) if elapsed else None,
            f"{prefix}_p95_ms": percentile(elapsed, 0.95),
        }
    (args.out / "failures.jsonl").write_text(
        "".join(
            json.dumps(r) + "\n" for r in chain(*groups.values()) if not r["passed"]
        )
    )
    text = json.dumps(summary, indent=2)
    (args.out / "summary.json").write_text(text + "\n")
    print(text)
    if any(
        r["passed"] != args.count
        or r["distinct_seeds"] != args.count
        or r["total"] != args.count
        for r in summary.values()
    ):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
