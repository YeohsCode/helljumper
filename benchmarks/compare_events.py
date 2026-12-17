"""Verify replay compatibility before computing differences against the first run."""

import argparse
import json
from pathlib import Path


def compare(reports):
    baseline = reports[0]
    result = []
    for run in reports:
        if (
            any(run[k] != baseline[k] for k in ("system", "fps", "chunk_ms"))
            or run["cases"].keys() != baseline["cases"].keys()
        ):
            raise ValueError("Replay conditions differ")
        for name, case in run["cases"].items():
            left = baseline["cases"][name]
            if any(case[k] != left[k] for k in ("input_sha256", "changes")):
                raise ValueError(f"Changed replay input for {name}")
        out = {
            key: value for key, value in run.items() if key not in ("cases", "system")
        }
        out["f1_delta_pp"] = round((run["f1"] - baseline["f1"]) * 100, 3)
        out["by_case"] = {
            name: [c["tp"], c["fp"], c["fn"]] for name, c in run["cases"].items()
        }
        out["different_consumed_pts"] = [
            name
            for name, c in run["cases"].items()
            if consumed(c) != consumed(baseline["cases"][name])
        ]
        result.append(out)
    return result


def consumed(case):
    return [r["pts_ms"] for r in case["updates"] if r["event"] != "gap"]


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("reports", nargs="+", type=Path)
    print(
        json.dumps(
            compare([json.loads(path.read_text()) for path in p.parse_args().reports]),
            indent=2,
        )
    )
