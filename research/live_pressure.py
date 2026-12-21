"""Read two real ScreenCaptureKit streams under equal consumer pauses. No UI input."""

import argparse
import asyncio
import json
import time
from contextlib import aclosing

from helljumper.platforms.macos.capture import capture

from .travelhub_events import changed


async def measure(args, capacity):
    stats = {}
    stream = capture(
        4,
        args.window,
        region=args.region,
        capture_fps=12,
        stats=stats,
        queue_capacity=capacity,
    )
    checkpoints = []
    async with aclosing(stream):
        first = await anext(stream)
        last = first
        for i in range(12):
            # Let the actual SCK producer keep running during the consumer stall.
            await asyncio.sleep(0.8)
            previous = last
            deadline = time.monotonic_ns()
            gaps = []
            while last.callback_ns < deadline:
                last = await asyncio.wait_for(anext(stream), 3)
                if last.discontinuity:
                    gaps.append(last.discontinuity)
            checkpoints.append(
                {
                    "window": i,
                    "frame": last.frame,
                    "pts_ms": last.pts_ms,
                    "fresh_ms": round(
                        (time.monotonic_ns() - last.callback_ns) / 1e6, 2
                    ),
                    "idle": last.idle,
                    "changed": changed(previous.pixels, last.pixels),
                    "gaps": gaps,
                    **stats,
                }
            )
    return {"capacity": capacity, "samples": checkpoints}


async def main(args):
    print(json.dumps(await asyncio.gather(*(measure(args, c) for c in (3, 12)))))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--window", type=int, required=True)
    parser.add_argument("--region", type=int, nargs=4, required=True)
    asyncio.run(main(parser.parse_args()))
