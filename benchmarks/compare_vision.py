"""Pair independent SCK runs by case, seed and rendered layout."""

import argparse
import json
from collections import Counter
from pathlib import Path

from helljumper.harness.vision import parse_reading

if __package__:
    from .score_vision import assess
else:
    from score_vision import assess


def opening_stage(responses, target, outcome):
    """First point of failure for an opening task, one label per trial."""
    if outcome["actions"]:
        if outcome["wrong_clicks"]:
            return "wrong_click"
        return "verified" if outcome["passed"] else "unverified"
    if not responses:
        return "no_response"
    readings = [parse_reading(raw, target) for raw in responses]
    if any(r.state == "ready" for r in readings):
        return "parsed_without_dispatch"
    verbs = {r.text.split(maxsplit=1)[0] for r in readings if r.text.strip()}
    if "OPEN" in verbs:
        return "invalid_open"
    if "DETAIL" in verbs:
        return "premature_detail"
    if any(r.state != "wait" for r in readings):
        return "other_output"
    return "wait_or_silence_only"


def load(folder):
    rows = {}
    settings = set()
    with (folder / "records.jsonl").open() as records:
        for line in records:
            row = json.loads(line)
            pred, truth = row["prediction"], row["truth"]
            key = (pred["case"], pred["seed"])
            if key in rows or pred["source"] != "ScreenCaptureKit":
                raise ValueError(f"Unexpected record {key}")
            settings.add(
                tuple(
                    pred[k] for k in ("protocol", "code", "bits", "backend", "revision")
                )
            )
            transition = next(
                (
                    t["display_call_ns"]
                    for t in truth
                    if t["event"] in {"ready", "retry"}
                ),
                None,
            )
            observed = {
                event["response"]
                for event in pred.get("updates", ())
                if transition is not None
                and event["metrics"].get("sealed_ns", 0) >= transition
                and event.get("response")
            }
            rows[key] = (truth[0]["rows"], assess(pred, truth), sorted(observed))
    if len(settings) != 1:
        raise ValueError("Mixed settings")
    return settings.pop(), rows


def pair(first, second, count=30):
    a, left = load(first)
    b, right = load(second)
    if a[:3] != b[:3] or a[3] == b[3] or left.keys() != right.keys():
        raise ValueError("Incompatible conditions or case set")
    result = {"systems": [a[3], b[3]], "code": a[1], "bits": a[2], "cases": {}}
    for case in ("open", "retarget", "retry", "stop", "unchanged"):
        keys = sorted(k for k in left if k[0] == case)
        if len(keys) != count or any(left[k][0] != right[k][0] for k in keys):
            raise ValueError(f"Missing cases or different ground truth in {case}")
        joint = [k for k in keys if left[k][1]["passed"] and right[k][1]["passed"]]
        result["cases"][case] = {
            "pairs": len(keys),
            "passed": [
                sum(side[k][1]["passed"] for k in keys) for side in (left, right)
            ],
            "wrong_clicks": [
                sum(side[k][1]["wrong_clicks"] for k in keys) for side in (left, right)
            ],
            "joint_successes": len(joint),
            "response_case_counts_after_change": [
                dict(
                    Counter(text for key in keys for text in side[key][2]).most_common()
                )
                for side in (left, right)
            ],
            "paired_dispatch_ms": [
                [k[1], left[k][1]["dispatch_ms"], right[k][1]["dispatch_ms"]]
                for k in joint
                if case in ("open", "retarget")
            ],
        }
        if case in ("open", "retarget"):
            target = "B" if case == "open" else "C"
            result["cases"][case]["opening_stage_after_change"] = [
                dict(
                    Counter(opening_stage(side[k][2], target, side[k][1]) for k in keys)
                )
                for side in (left, right)
            ]
    return result


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("first", type=Path)
    p.add_argument("second", type=Path)
    args = p.parse_args()
    print(json.dumps(pair(args.first, args.second), indent=2))
