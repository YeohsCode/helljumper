"""Challenge stationary reuse with real visual anchors. No input or fallback."""

import argparse
import asyncio
import hashlib
import io
import json
import time
from pathlib import Path

import numpy as np
from PIL import Image

from helljumper.harness.decision import Config, Planner
from helljumper.provenance import execution_manifest

from .travelhub_context import StationaryContext
from .travelhub_grounding import RULES, SCHEMA, decode_point, detect, grade

ANCHORS = {
    "Check availability button for Le Meurice": "The Le Meurice hotel name link on the same result card as Check availability",
    "Increase Rooms (+) in Guests": "The Rooms text label in the open Guests panel, to the left of the room count",
    "Increase Adults (+) in Guests": "The Adults text label in the open Guests panel, to the left of the adult count",
    "February 4, 2027 in the calendar": "The February 2027 month heading above the calendar dates",
    "Go button next to the TOP header Quick search field, not the footer": "The modules link in the TOP navigation bar, next to the Go button",
}


async def detect_pair(planner, image, target):
    """One image request, no stored seed coordinates or labels."""
    schema = {
        "type": "object",
        "required": ["control", "anchor"],
        "properties": {"control": SCHEMA, "anchor": SCHEMA},
        "additionalProperties": False,
    }
    buf = io.BytesIO()
    image.save(buf, format="PNG", compress_level=1)
    start = time.monotonic_ns()
    async with asyncio.timeout(planner.config.timeout_s):
        raw = await planner.session.complete(
            {"control": target, "anchor": ANCHORS[target], "frame_size": image.size},
            RULES
            + " Locate both control and anchor in the same image. The anchor is a text or heading, not necessarily clickable. Mark both invisible if their association is uncertain.",
            schema,
            png=buf.getvalue(),
        )
    response = json.loads(raw)
    control = decode_point(json.dumps(response["control"]), image.size)
    anchor = decode_point(json.dumps(response["anchor"]), image.size)
    return control, {
        "raw": raw,
        "point_px": anchor,
        "usage": planner.session.usage,
        "transport": planner.session.last_call,
        "latency_ms": (time.monotonic_ns() - start) / 1e6,
    }


def anchor_patch(image, point):
    x, y = point
    if not (40 <= x <= image.width - 40 and 12 <= y <= image.height - 12):
        raise ValueError("Clipped anchor")
    data = np.asarray(
        image.crop((x - 40, y - 12, x + 40, y + 12)).convert("L"), dtype=np.int16
    )
    if data.std() < 8:
        raise ValueError("Uninformative anchor")
    return data


async def run(args, out):
    def emit(**data):
        print(json.dumps(data, ensure_ascii=False), file=out, flush=True)

    source = args.source.read_bytes()
    meta, *records = map(json.loads, source.splitlines())
    planner = Planner(Config.read(Path("helljumper.toml")))
    if meta["model"] != planner.config.model:
        raise ValueError("Expected the same detector")
    emit(
        provenance=execution_manifest(Path.cwd()),
        model=planner.config.model,
        joint=args.joint,
        source_sha256=hashlib.sha256(source).hexdigest(),
        script_sha256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
    )
    seeds = {}
    try:
        for row in records:
            target = row["target"]
            path = args.folder / (row["name"] + ".png")
            if hashlib.sha256(path.read_bytes()).hexdigest() != row["sha256"]:
                raise ValueError("Changed capture")
            with Image.open(path) as source_image:
                image = source_image.convert("RGB")
            if row["seed"]:
                result = row["result"]
                if (
                    hashlib.sha256(image.tobytes()).hexdigest()
                    != result["source_rgb_sha256"]
                ):
                    raise ValueError("Source mismatch")
                if args.joint:
                    initial, label = await detect_pair(planner, image, target)
                else:
                    initial = decode_point(result["raw"], image.size)
                    label = await detect(planner, image, ANCHORS[target])
                anchor = label["point_px"]
                emit(
                    target=target,
                    seed=row["name"],
                    anchor=label,
                    initial=initial,
                    hit=grade(initial, row["box"]),
                )
                if initial and anchor:
                    seeds[target] = (
                        StationaryContext(image, initial),
                        anchor,
                        anchor_patch(image, anchor),
                    )
                continue
            point = None
            reason = "no_seed"
            if target in seeds:
                tracker, anchor, template = seeds[target]
                if image.size != tracker.core.size:
                    reason = "resized"
                else:
                    try:
                        current = anchor_patch(image, anchor)
                    except ValueError:
                        reason = "no_anchor"
                    else:
                        if np.any(np.abs(current - template) > 40):
                            reason = "anchor_changed"
                        else:
                            point = tracker.check(image)
                            reason = (
                                "matched" if point else "no_unique_stationary_match"
                            )
            emit(
                target=target,
                name=row["name"],
                point=point,
                reason=reason,
                box=row["box"],
                hit=grade(point, row["box"]),
            )
    finally:
        await planner.close()


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("source", type=Path)
    p.add_argument("folder", type=Path)
    p.add_argument("--joint", action="store_true")
    p.add_argument("--out", type=Path, required=True)
    args = p.parse_args()
    with args.out.open("x") as out:
        asyncio.run(run(args, out))
