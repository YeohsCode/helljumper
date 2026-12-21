"""Match browser pixel wakeups to later EfficientStream results by source frame."""

import hashlib
import json
from pathlib import Path
from statistics import median

INDEX = Path("benchmarks/integration/travelhub-mac-2026-12-21.jsonl")


def audit(index=INDEX, root=Path("runs/mac21")):
    records = []
    for trial in map(json.loads, index.read_bytes().splitlines()):
        if trial["kind"] != "trial" or trial["arm"] != "observer":
            continue
        raw = (root / trial["trial"] / "events.jsonl").read_bytes()
        if hashlib.sha256(raw).hexdigest() != trial["sha256"]:
            raise ValueError(f"Changed event log for {trial['trial']}")
        events = list(map(json.loads, raw.splitlines()))
        frames = {e["frame"]: e for e in events if e["kind"] == "frame"}
        proposals = {e["frame"]: e for e in events if e["kind"] == "proposal"}
        observations = [e for e in events if e["kind"] == "observer"]
        for wake in (e for e in events if e["kind"] == "wake"):
            anchor = wake["anchor_frame"]
            frame = frames[wake["frame"]]
            if frame["receipt"] != proposals[anchor]["id"]:
                raise ValueError("Frame does not carry the action receipt")
            (event,) = [
                e
                for e in observations
                if frame["frame"] in e["output"]["metrics"]["frames"]
            ]
            output = event["output"]
            metrics = output["metrics"]
            records.append(
                {
                    "trial": trial["trial"],
                    "action_id": frame["receipt"],
                    "anchor": anchor,
                    "wake_frame": frame["frame"],
                    "wake_source": wake["source"],
                    "latest_observer_frame_at_wake": max(
                        (
                            e["output"]["frame"]
                            for e in observations
                            if e["ns"] <= wake["ns"]
                        ),
                        default=None,
                    ),
                    "observer_frames": metrics["frames"],
                    "wake_ns": wake["ns"],
                    "observer_ns": event["ns"],
                    "delay_after_wake_ms": round((event["ns"] - wake["ns"]) / 1e6, 3),
                    "page_refresh": metrics["page_refresh"],
                    "comparison_answer": (output.get("comparison") or {}).get("answer"),
                    "native_output": output["raw"],
                }
            )
    return {
        "scope": "Post-hoc match of browser screenshot pairs. Delay is measured from wake log to observer log. No native capture or independent semantic grading.",
        "index": str(index),
        "median_delay_after_wake_ms": median(r["delay_after_wake_ms"] for r in records),
        "records": records,
    }


if __name__ == "__main__":
    print(json.dumps(audit(), indent=2, ensure_ascii=False))
