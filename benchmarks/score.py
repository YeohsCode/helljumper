"""Score change detection against the recorded timeline."""

import argparse
import json
from pathlib import Path


def score(records, truth):
    detected = [r for r in records if r["event"] == "changed"]
    hits = [r for r in detected if r["start_ms"] <= truth["pts_ms"] < r["end_ms"]]
    tp = int(bool(hits))
    return {
        "backend": "mock",
        "seed": truth["seed"],
        "truth": truth["event"],
        "tp": tp,
        "fp": len(detected) - tp,
        "fn": 1 - tp,
        "chunk_wait_ms": hits[0]["end_ms"] - truth["pts_ms"] if tp else None,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("traces", type=Path)
    args = parser.parse_args()
    totals = {"tp": 0, "fp": 0, "fn": 0}
    for path in sorted(args.traces.glob("*.truth.jsonl")):
        truth = json.loads(path.read_text())
        events = path.with_name(path.name.replace(".truth.", ".events."))
        records = (
            [json.loads(line) for line in events.read_text().splitlines()]
            if events.exists()
            else []
        )
        if any(r["backend"] != "mock" for r in records):
            parser.error("Only change detection traces from mock are supported")
        row = score(records, truth)
        for k in totals:
            totals[k] += row[k]
        print(json.dumps(row))
    if totals["tp"] + totals["fn"] == 0:
        parser.error("No truth files")
    matched = 2 * totals["tp"]
    print(
        json.dumps(
            {
                "metric": "mock_change_f1",
                "value": matched / (matched + totals["fp"] + totals["fn"]),
                **totals,
            }
        )
    )
