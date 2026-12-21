"""Audit recorded detector replies and repeat pixel comparisons without calling a model."""

import argparse
import hashlib
import json
import statistics
from collections import Counter
from pathlib import Path

from .travelhub_grounding import decode_point, grade
from .travelhub_relocate import TargetCache
from .travelhub_transfer import digest, read_image


def metrics(rows):
    elapsed = sum(r["ms"] for r in rows)
    remote = [r for r in rows if r["remote"] is not None]
    local = [r["ms"] for r in rows if r["remote"] is None]
    return {
        "cases": len(rows),
        "hits": sum(r["hit"] and r["point"] is not None for r in rows),
        "abstentions": sum(r["hit"] and r["point"] is None for r in rows),
        "misses": sum(not r["hit"] and r["point"] is None for r in rows),
        "wrong": sum(not r["hit"] and r["point"] is not None for r in rows),
        "requests": len(remote),
        "tokens": sum(r["remote"]["usage"]["totalTokens"] for r in remote),
        "seconds": round(elapsed / 1000, 3),
        "local_median_ms": round(statistics.median(local), 2) if local else None,
        "paths": dict(Counter(r["reason"] for r in rows)),
    }


def require(condition, message):
    if not condition:
        raise ValueError(message)


def review(folder, labels, arm, path):
    data = path.read_bytes()
    header, *rows = map(json.loads, data.splitlines())
    require(
        header["arm"] == arm and digest(labels) == header["labels_sha256"],
        "Mismatched inputs",
    )
    tracker = Path(__file__).with_name("travelhub_relocate.py")
    if arm != "fresh":
        archived = path.with_name(arm + "_tracker.py")
        hashes = {digest(f.read_bytes()) for f in (tracker, archived) if f.is_file()}
        require(header["tracker_sha256"] in hashes, "Tracker changed")
    groups = json.loads(labels)
    index = 0
    for group in groups:
        cache = TargetCache(recent=arm == "recent")
        for case in group["checks"]:
            row = rows[index]
            index += 1
            require(
                row["group"] == group["name"]
                and all(row[k] == v for k, v in case.items()),
                "Incorrect case",
            )
            image = read_image(folder, case)
            point = None
            reason = "fresh" if arm == "fresh" else "initial"
            if arm != "fresh":
                point, reason = cache.match(image, group["target"])
            require(reason == row.get("reason", "fresh"), "Changed decision")
            remote = row["remote"]
            if point is None:
                require(remote is not None, "Missing detector data")
                transport = remote["transport"]
                require(
                    transport["image_inputs"] == 1
                    and not transport["persistent"]
                    and transport["session_turn"] == 1,
                    "Unexpected call",
                )
                if arm == "fresh":
                    require(
                        remote["target"] == group["target"]
                        and remote["source_rgb_sha256"]
                        == hashlib.sha256(image.tobytes()).hexdigest(),
                        "Detector input mismatch",
                    )
                    point = decode_point(remote["raw"], image.size)
                else:
                    response = json.loads(remote["raw"])
                    point = decode_point(json.dumps(response["control"]), image.size)
                    anchor = decode_point(json.dumps(response["anchor"]), image.size)
                    require(anchor == remote["anchor_px"], "Anchor mismatch")
                    rejection = cache.remember(image, point, anchor)
                    require(
                        rejection == remote.get("rejected_seed"),
                        "Seed validation changed",
                    )
                require(point == remote["point_px"], "Reply mismatch")
            else:
                require(remote is None, "Unexpected call")
            require(
                point == row["point"] and grade(point, case["box"]) == row["hit"],
                "Replay differs",
            )
            row["reason"] = reason
            if remote:
                row["remote"] = {
                    "raw": remote["raw"],
                    "usage": remote["usage"],
                    "rejected_seed": remote.get("rejected_seed"),
                }
    require(index == len(rows), "Extra records")
    return {
        "model": header["model"],
        "log_sha256": digest(data),
        "script_sha256": header["script_sha256"],
        "tracker_sha256": header.get("tracker_sha256"),
        "totals": metrics(rows),
        "groups": {
            g["name"]: metrics([r for r in rows if r["group"] == g["name"]])
            for g in groups
        },
        "rows": rows,
    }


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("folder", type=Path)
    p.add_argument(
        "--labels",
        type=Path,
        default=Path(__file__).with_name("travelhub_transfer.json"),
    )
    p.add_argument("--out", type=Path, required=True)
    args = p.parse_args()
    labels = args.labels.read_bytes()
    report = {"labels_sha256": digest(labels)}
    for arm in ("fresh", "reuse", "recent"):
        report[arm] = review(
            args.folder / "frames", labels, arm, args.folder / (arm + ".jsonl")
        )
        print(arm, report[arm]["totals"])
    require(
        report["fresh"]["model"]
        == report["reuse"]["model"]
        == report["recent"]["model"],
        "Model changed",
    )
    with args.out.open("x") as out:
        json.dump(report, out, indent=2, ensure_ascii=False)
        out.write("\n")
