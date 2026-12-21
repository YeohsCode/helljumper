"""Observe a real, already positioned window without sending actions or Terra requests."""

import argparse
import asyncio
import hashlib
from collections import Counter
from pathlib import Path

from PIL import ImageChops

from helljumper.models.weights import DEFAULT_OBSERVER, MANIFEST

from .live_pair import LiveTrial


class QuietTrial(LiveTrial):
    async def baseline(self):
        # Count distinct visits, never consecutive identical frames as repeats.
        visits = Counter()
        last = None
        index = -1
        while True:
            await self.wait_for(
                lambda index=index: self.latest and self.latest.frame > index
            )
            frame = self.latest
            if frame.discontinuity:
                raise ValueError("Broken baseline")
            key = hashlib.sha256(frame.pixels.tobytes()).digest()
            if key != last:
                visits[key] += 1
            last, index = key, frame.frame
            if frame.pts_ms >= 2000:
                break
        return {key for key, n in visits.items() if n >= 2} | {last}

    async def measure(self):
        known = await self.baseline()
        self.anchor = self.latest
        self.stage = "quiet"
        self.record(
            "baseline",
            frame=self.anchor.frame,
            pts_ms=self.anchor.pts_ms,
            states=len(known),
        )
        prev = self.anchor
        while prev.pts_ms < self.anchor.pts_ms + 12000:
            await self.wait_for(lambda prev=prev: self.latest.frame > prev.frame)
            frame = self.latest
            if frame.discontinuity:
                raise ValueError("Broken observation")
            # Shadow measurement only. Do not suppress the actual model's event.
            self.record(
                "state",
                frame=frame.frame,
                pts_ms=frame.pts_ms,
                repeated=hashlib.sha256(frame.pixels.tobytes()).digest() in known,
            )
            delta = ImageChops.difference(prev.pixels, frame.pixels)
            if box := delta.getbbox():
                self.record("delta", frame=frame.frame, pts_ms=frame.pts_ms, bbox=box)
            prev = frame

    async def run_quiet(self):
        try:
            self.record(
                "config",
                condition=self.city,
                revision=MANIFEST[DEFAULT_OBSERVER]["revision"],
                window=self.window.number,
                region=self.args.region,
                sha256={
                    p.name: hashlib.sha256(p.read_bytes()).hexdigest()
                    for p in (
                        Path(__file__),
                        Path(__file__).with_name("live_pair.py"),
                        Path("src/helljumper/platforms/macos/capture.py"),
                    )
                },
            )
            await self.load()
            async with asyncio.timeout(30), asyncio.TaskGroup() as tasks:
                workers = [
                    tasks.create_task(self.produce()),
                    tasks.create_task(self.observation()),
                ]
                try:
                    await self.measure()
                finally:
                    for t in workers:
                        t.cancel()
            self.record(
                "quiet_end",
                pts_ms=self.latest.pts_ms,
                signals=self.signals,
                calls=self.calls,
                processed=self.processed,
                **self.capture_stats,
            )
        finally:
            self.log.close()
            if self.model:
                await self.model.cancel(1)
                await self.model.close()


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--window", type=int, required=True)
    p.add_argument("--region", type=int, nargs=4, required=True)
    p.add_argument(
        "--condition",
        dest="city",
        choices=("empty", "focused", "edit", "toggle"),
        required=True,
    )
    p.add_argument("--out", type=Path, required=True)
    p.set_defaults(arm="efficient")
    asyncio.run(QuietTrial(p.parse_args()).run_quiet())
