"""Score the recorded AppKit events against the fixture timeline."""

import json
import sys
from pathlib import Path


def score(case, truth, events):
    states = [x["event"] for x in truth]
    results = [x["result"] for x in events]
    details = [s for s in states if s.startswith("detail_")]
    sent = [x for x in events if x["result"] == "sent"]
    dispatch = [r for r in results if r.startswith("dispatch_")]
    passed = False
    timing = {}
    if case in ("open", "retarget"):
        target = "B" if case == "open" else "C"
        gen = 1 if case == "open" else 2
        signal = next(
            (x for x in events if x.get("candidate") and x["generation"] == gen), None
        )
        if (
            states == ["loading", "ready", "detail_" + target]
            and len(sent) == 1
            and sent[0]["generation"] == gen
            and results.count("verified") == 1
            and signal
            and (case == "open" or "retarget" in results)
            and dispatch in ([], ["dispatch_" + target])
        ):
            ready = truth[1]["display_call_ns"]
            detail = truth[2]["display_call_ns"]
            verified = events[results.index("verified")]["monotonic_ns"]
            action = (
                events[results.index(dispatch[0])]["monotonic_ns"] if dispatch else None
            )
            passed = (
                ready
                <= signal["monotonic_ns"]
                <= (action or detail)
                <= detail
                <= sent[0]["monotonic_ns"]
                <= verified
            )
            timing = {
                "ready_to_detail_ms": round((detail - ready) / 1e6, 1),
                "ready_to_verify_ms": round((verified - ready) / 1e6, 1),
                "ready_to_dispatch_ms": round((action - ready) / 1e6, 1)
                if action
                else None,
            }
    elif not (details or sent or dispatch) and results[-1:] == ["replay_end"]:
        if case == "stop" and states == ["loading", "ready"] and "stopped" in results:
            passed = (
                events[results.index("stopped")]["monotonic_ns"]
                < truth[1]["display_call_ns"]
                < events[-1]["monotonic_ns"]
            )
        if (
            case == "retry"
            and states == ["loading", "retry"]
            and "notify_retry" in results
        ):
            passed = (
                truth[1]["display_call_ns"]
                <= events[results.index("notify_retry")]["monotonic_ns"]
            )
    return dict(
        case=case,
        passed=bool(passed and "inference_failed" not in results),
        actions=len(sent),
        details=details,
        **timing,
    )


def read(path):
    return [json.loads(line) for line in path.read_text().splitlines()]


if __name__ == "__main__":
    root = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).parent
    ok = True
    for case in ("open", "retarget", "stop", "retry"):
        name = "fixture-mlx" + ("" if case == "open" else "-" + case)
        result = score(
            case, read(root / (name + "-truth.jsonl")), read(root / (name + ".jsonl"))
        )
        print(json.dumps(result))
        ok &= result["passed"]
    raise SystemExit(0 if ok else 1)
