"""Offline real-frame localization benchmark. No desktop input or planner actions."""

import argparse
import asyncio
import hashlib
import io
import json
import time
from pathlib import Path

from PIL import Image

from helljumper.harness.decision import Config, Planner
from helljumper.provenance import execution_manifest

from .travelhub_grounding import detect, grade
from .travelhub_relocate import TargetCache


def digest(data):
    return hashlib.sha256(data).hexdigest()


def read_image(folder, case):
    data = (folder / case["path"]).read_bytes()
    if digest(data) != case["sha256"]:
        raise ValueError("Capture changed")
    with Image.open(io.BytesIO(data)) as image:
        return image.convert("RGB")


async def run(args):
    labels = args.labels.read_bytes()
    groups = json.loads(labels)
    planner = Planner(Config.read(Path("helljumper.toml")))
    if not planner.session:
        raise RuntimeError("Requires Codex stdio")
    args.out.parent.mkdir(parents=True, exist_ok=True)
    with args.out.open("x", buffering=1) as out:

        def emit(**record):
            print(json.dumps(record, ensure_ascii=False), file=out)

        emit(
            arm=args.arm,
            model=planner.config.model,
            labels_sha256=digest(labels),
            script_sha256=digest(Path(__file__).read_bytes()),
            tracker_sha256=digest(
                Path(__file__).with_name("travelhub_relocate.py").read_bytes()
            ),
            provenance=execution_manifest(Path.cwd()),
        )
        try:
            for group in groups:
                cache = TargetCache(recent=args.arm == "recent")
                target = group["target"]
                for case in group["checks"]:
                    image = read_image(args.frames, case)
                    start = time.perf_counter_ns()
                    if args.arm == "fresh":
                        result = await detect(planner, image, target)
                        point = result["point_px"]
                        reason = "fresh"
                    else:
                        point, reason, result = await cache.locate(
                            planner, image, target
                        )
                    ms = (time.perf_counter_ns() - start) / 1e6
                    hit = grade(point, case["box"])
                    emit(
                        group=group["name"],
                        **case,
                        point=point,
                        hit=hit,
                        ms=ms,
                        remote=result,
                        reason=reason,
                    )
                    print(
                        group["name"], case["path"], point, hit, round(ms), flush=True
                    )
        finally:
            await planner.close()


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("frames", type=Path)
    p.add_argument(
        "--labels",
        type=Path,
        default=Path(__file__).with_name("travelhub_transfer.json"),
    )
    p.add_argument("--arm", choices=("fresh", "reuse", "recent"), required=True)
    p.add_argument("--out", type=Path, required=True)
    asyncio.run(run(p.parse_args()))
