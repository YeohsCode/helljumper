"""Measure patch reuse against labelled changes, with a single real Terra seed per control."""

import argparse
import asyncio
import hashlib
import json
import time
from pathlib import Path

import cv2
from PIL import Image

from helljumper.harness.decision import Config, Planner
from helljumper.provenance import execution_manifest

from .travelhub_grounding import detect, grade
from .travelhub_tracking import Patch


# Hand-labelled screenshot centers and interiors are used only for scoring.
def cases(controls, review):
    def box(x, y, dx=18, dy=10):
        return [x - dx, y - dy, x + dx, y + dy]

    yield (
        controls,
        "Done button of the open Guests panel",
        [
            ("guests2", [845, 543, 1090, 583]),
            ("guests3", [845, 543, 1090, 583]),
            ("closed3", None),
            ("calendar", None),
        ],
    )
    yield (
        controls,
        "Increase Adults (+) in Guests",
        [
            ("guests2", box(1074, 389, 12, 12)),
            ("guests3", box(1074, 389, 12, 12)),
            ("closed3", None),
        ],
    )
    yield (
        controls,
        "January 7 in the right hand calendar for January 2027",
        [
            ("calendar", box(850, 677, 8, 15)),
            ("checkin", box(850, 677, 8, 15)),
            ("dates", None),
        ],
    )
    yield (
        controls,
        "Barcelona, Spain suggestion in the destination menu",
        [("partial", [35, 449, 578, 500]), ("barcelona", None), ("dates", None)],
    )
    close = [
        (104, 216),
        (104, 216),
        (129, 184),
        (158, 148),
        (165, 140),
        (217, 76),
        (225, 66),
        (270, 60),
        (277, 65),
        (304, 95),
        (306, 97),
        (381, 180),
        (389, 188),
        (430, 206),
        (437, 200),
        (463, 167),
    ]
    yield (
        review,
        "Close button of the TravelHub Limited Offer dialog, not the browser restore prompt",
        [
            (f"{9 + i // 2:03}" + ("-reply" if i % 2 else ""), box(x * 4, y * 4))
            for i, (x, y) in enumerate(close)
        ]
        + [("007", None), ("008", None)],
    )


def holdout(controls, review):
    for target, y in (
        ("Increase Rooms (+) in Guests", 499),
        ("Increase Adults (+) in Guests", 389),
    ):
        box = [1062, y - 12, 1086, y + 12]
        yield (
            controls,
            target,
            [(n, box) for n in ("rooms1", "rooms2", "adult3")] + [("away", None)],
        )
    yield (
        controls,
        "February 4, 2027 in the calendar",
        [
            ("feb", [842, 622, 858, 652]),
            ("feb1", [842, 622, 858, 652]),
            ("mar", [691, 622, 707, 652]),
            ("apr", None),
        ],
    )
    yield (
        controls,
        "Go button next to the TOP header Quick search field, not the footer",
        [
            ("docs", [1068, 19, 1110, 39]),
            ("typed", [1068, 19, 1110, 39]),
            ("below", None),
        ],
    )


def results(controls, review):
    button = [1060, 601, 1218, 640]
    yield (
        controls,
        "Check availability button for Le Meurice",
        [
            ("afterClose", button),
            ("stars", button),
            ("cheapest", None),
            ("top", button),
            *((f"offer{i}", None) for i in range(5)),
            ("detail", None),
        ],
    )


async def run(args, out):
    def emit(**data):
        print(json.dumps(data, ensure_ascii=False), file=out, flush=True)

    planner = Planner(Config.read(Path("helljumper.toml")))
    emit(
        provenance=execution_manifest(Path.cwd()),
        model=planner.config.model,
        opencv=cv2.__version__,
        script_sha256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
    )
    try:
        suite = {"results": results, "holdout": holdout, "initial": cases}[args.suite]
        for folder, target, checks in suite(args.controls, args.review):
            patch = None
            for i, (name, box) in enumerate(checks):
                path = folder / (name + ".png")
                with Image.open(path) as image:
                    pixels = image.convert("RGB")
                if i == 0:
                    result = await detect(planner, pixels, target)
                    if result["point_px"] is not None:
                        patch = Patch(pixels, result["point_px"])
                elif patch is None:
                    emit(target=target, name=name, status="missing_seed")
                    continue
                else:
                    start = time.monotonic_ns()
                    result = patch.locate(pixels)
                    result["latency_ms"] = (time.monotonic_ns() - start) / 1e6
                emit(
                    target=target,
                    name=name,
                    sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
                    seed=i == 0,
                    box=box,
                    result=result,
                    hit=grade(result["point_px"], box),
                )
    finally:
        await planner.close()


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("controls", type=Path)
    p.add_argument(
        "--suite", choices=("initial", "holdout", "results"), default="initial"
    )
    p.add_argument(
        "--review",
        type=Path,
        default=Path(".local/osworld/terra-minicpm-052-16/planner/review/1"),
    )
    p.add_argument("--out", type=Path, required=True)
    args = p.parse_args()
    with args.out.open("x") as out:
        asyncio.run(run(args, out))
