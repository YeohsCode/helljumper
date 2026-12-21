"""Offline-only disambiguation of stationary controls using two surrounding regions."""

import argparse
import hashlib
import json
import time
from pathlib import Path

import cv2
import numpy as np
from PIL import Image

from .travelhub_grounding import decode_point, grade
from .travelhub_tracking import Patch


class StationaryContext:
    """Check an ambiguous high-scoring patch at its original position only."""

    def __init__(self, image, point):
        self.point = list(point)
        self.core = Patch(image, point)
        x, y = point
        self.templates = []
        for radius in (64, 128):
            left, top = max(0, x - 128), max(0, y - radius)
            region = image.crop(
                (left, top, min(image.width, x + 128), min(image.height, y + radius))
            )
            self.templates.append((x - left, y - top, np.asarray(region.convert("L"))))

    def check(self, image):
        if image.size != self.core.size:
            raise ValueError("Viewport changed")
        gray = np.asarray(image.convert("L"))
        core = cv2.matchTemplate(gray, self.core.template, cv2.TM_CCOEFF_NORMED)
        dx, dy = self.core.offset
        x, y = self.point
        if core[y - dy, x - dx] < 0.85:
            return None
        support = np.full(gray.shape, -1, dtype=np.float32)
        for ox, oy, template in self.templates:
            scores = cv2.matchTemplate(gray, template, cv2.TM_CCOEFF_NORMED)
            region = support[oy : oy + scores.shape[0], ox : ox + scores.shape[1]]
            np.maximum(region, scores, out=region)
        combined = np.minimum(
            core, support[dy : dy + core.shape[0], dx : dx + core.shape[1]]
        )
        _, best, _, (col, row) = cv2.minMaxLoc(combined)
        if (col + dx, row + dy) != (x, y) or best < 0.85:
            return None
        combined[max(0, row - 6) : row + 7, max(0, col - 6) : col + 7] = -1
        if best - cv2.minMaxLoc(combined)[1] < 0.10:
            return None
        return self.point


def replay(args):
    source = args.source.read_bytes()
    meta, *records = map(json.loads, source.splitlines())
    results = []
    seeds = {}
    for item in records:
        name = item["name"]
        folder = args.review if name[:3].isdigit() else args.controls
        path = folder / (name + ".png")
        if hashlib.sha256(path.read_bytes()).hexdigest() != item["sha256"]:
            raise ValueError("Control capture changed")
        with Image.open(path) as image:
            pixels = image.convert("RGB")
        target = item["target"]
        if item["seed"]:
            detection = item["result"]
            if (
                detection["source_rgb_sha256"]
                != hashlib.sha256(pixels.tobytes()).hexdigest()
            ):
                raise ValueError("Seed differs from detector input")
            point = decode_point(detection["raw"], pixels.size)
            if point is None:
                raise ValueError("Missing initial detection")
            seeds[target] = StationaryContext(pixels, point)
            continue
        tracker = seeds[target]
        start = time.monotonic_ns()
        match = tracker.core.locate(pixels)
        point = match["point_px"]
        attempted = point is None and match["score"] >= 0.85
        if attempted:
            point = tracker.check(pixels)
        results.append(
            {
                "name": name,
                "target": target,
                "baseline": match,
                "context_attempted": attempted,
                "point_px": point,
                "latency_ms": (time.monotonic_ns() - start) / 1e6,
                "box": item["box"],
                "hit": grade(point, item["box"]),
            }
        )
    return {
        "source_sha256": hashlib.sha256(source).hexdigest(),
        "model": meta["model"],
        "opencv": cv2.__version__,
        "script_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        "results": results,
    }


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("source", type=Path)
    p.add_argument("controls", type=Path)
    p.add_argument(
        "--review",
        type=Path,
        default=Path(".local/osworld/terra-minicpm-052-16/planner/review/1"),
    )
    p.add_argument("--out", type=Path, required=True)
    args = p.parse_args()
    report = replay(args)
    with args.out.open("x") as out:
        json.dump(report, out, indent=2)
    for row in report["results"]:
        if row["context_attempted"] or not row["hit"]:
            print(row["target"], row["name"], row["point_px"], row["hit"])
