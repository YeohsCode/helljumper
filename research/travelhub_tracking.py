"""Track a recorded, real visual detection without passing labels to the tracker."""

import argparse
import hashlib
import json
import statistics
import time
from pathlib import Path

import cv2
import numpy as np
from PIL import Image

from .travelhub_events import DEFAULT, read_frames
from .travelhub_grounding import decode_point, grade


class Patch:
    def __init__(self, pixels, point, half_width=30, half_height=15):
        x, y = point
        self.size = pixels.size
        self.offset = half_width, half_height
        if not (
            half_width <= x <= pixels.width - half_width
            and half_height <= y <= pixels.height - half_height
        ):
            raise ValueError("Clipped seed")
        self.template = np.asarray(
            pixels.crop(
                (x - half_width, y - half_height, x + half_width, y + half_height)
            ).convert("L")
        )
        if self.template.std() < 8:
            raise ValueError("Insufficient texture")

    def locate(self, pixels):
        if pixels.size != self.size:
            raise ValueError("Viewport changed")
        scores = cv2.matchTemplate(
            np.asarray(pixels.convert("L")), self.template, cv2.TM_CCOEFF_NORMED
        )
        _, best, _, (x, y) = cv2.minMaxLoc(scores)
        dx, dy = self.offset
        scores[max(0, y - dy) : y + dy + 1, max(0, x - dx) : x + dx + 1] = -1
        runner_up = cv2.minMaxLoc(scores)[1]
        point = [x + dx, y + dy] if best >= 0.85 and best - runner_up >= 0.10 else None
        return {"point_px": point, "score": best, "runner_up": runner_up}


def run(args):
    labels = json.loads(args.labels.read_bytes())
    rows = read_frames(args.frames)
    meta, seed = map(json.loads, args.seed.read_text().splitlines())
    if (
        hashlib.sha256((args.frames / "frames.jsonl").read_bytes()).hexdigest()
        != labels["manifest_sha256"]
        or meta["labels_sha256"] != hashlib.sha256(args.labels.read_bytes()).hexdigest()
        or seed["frame"] != labels["controls"][0]["frame"]
        or seed["target"] != labels["controls"][0]["target"]
    ):
        raise ValueError("Seed and stream do not match")
    first = rows[seed["frame"] - 1]
    with Image.open(args.frames / first["path"]) as source:
        pixels = source.convert("RGB")
    point = decode_point(seed["raw"], pixels.size)
    if (
        not point
        or seed["sha256"] != first["sha256"]
        or seed["source_rgb_sha256"] != hashlib.sha256(pixels.tobytes()).hexdigest()
    ):
        raise ValueError("Missing or invalid original detection")
    patch = Patch(pixels, point)
    results = []
    for row in rows[seed["frame"] : labels["checks"][-1]["frame"]]:
        with Image.open(args.frames / row["path"]) as image:
            pixels = image.convert("RGB")
        began = time.monotonic_ns()
        result = patch.locate(pixels)
        result.update(
            frame=row["frame"],
            pts_ms=row["ms"],
            latency_ms=(time.monotonic_ns() - began) / 1e6,
        )
        results.append(result)
    checks = []
    for item in labels["checks"]:
        result = results[item["frame"] - seed["frame"] - 1]
        checks.append({**item, **result, "hit": grade(result["point_px"], item["box"])})
    report = {
        "model": meta["model"],
        "seed": seed,
        "opencv": cv2.__version__,
        "manifest_sha256": labels["manifest_sha256"],
        "results": results,
        "checks": checks,
        "median_ms": statistics.median(r["latency_ms"] for r in results),
    }
    with args.out.open("x") as output:
        json.dump(report, output, indent=2)
    print("tracking ms", report["median_ms"])
    for row in checks:
        print(row["frame"], row["point_px"], round(row["score"], 2), row["hit"])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--frames", type=Path, default=DEFAULT)
    parser.add_argument(
        "--labels", type=Path, default=Path("research/travelhub_motion.json")
    )
    parser.add_argument("--seed", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    run(parser.parse_args())
