"""Stream AppKit window frames to the model worker."""

import asyncio
import json
import sys
import time
from collections import OrderedDict

import AppKit as A
from PIL import Image

from helljumper.contracts import Frame, SessionConfig, UserCommand
from helljumper.harness.vision import SYSTEM
from helljumper.models.weights import MANIFEST
from helljumper.streaming.backend import Backend
from helljumper.streaming.scheduler import ChunkScheduler


def pixels(view):
    rect = view.bounds()
    bitmap = view.bitmapImageRepForCachingDisplayInRect_(rect)
    view.cacheDisplayInRect_toBitmapImageRep_(rect, bitmap)
    size = bitmap.pixelsWide(), bitmap.pixelsHigh()
    if bitmap.bitsPerPixel() != 32 or bitmap.isPlanar():
        raise ValueError("Expected packed 32-bit AppKit bitmap")
    flags = bitmap.bitmapFormat()
    layout = "ARGB" if flags & A.NSBitmapFormatAlphaFirst else "RGBA"
    if flags & A.NSBitmapFormatThirtyTwoBitLittleEndian:
        layout = layout[::-1]
    data = bitmap.bitmapData()
    if hasattr(data, "as_buffer"):
        data = data.as_buffer(bitmap.bytesPerRow() * size[1])
    return Image.frombytes(
        "RGBA", size, bytes(data), "raw", layout, bitmap.bytesPerRow()
    ).convert("RGB")


class QuoteStream:
    """Pump a bounded Backend on AppKit ticks. Only startup and teardown wait on MLX."""

    def __init__(self):
        self.visual = False
        self.recent = OrderedDict()
        self.loop = asyncio.new_event_loop()
        self.backend = Backend("efficientstream-mlx")
        self.run = self.loop.run_until_complete
        self.run(self.backend.start(SessionConfig("fixture", capacity=2)))
        self.consumer = self.loop.create_task(self.consume())
        self.latest = None
        self.origin = time.monotonic_ns()
        self.frame = 0
        self.trace("start", revision=MANIFEST[self.backend.name]["revision"])

    def trace(self, result, **fields):
        print(
            json.dumps(
                dict(
                    source=self.backend.name,
                    result=result,
                    monotonic_ns=time.monotonic_ns(),
                    **fields,
                ),
                ensure_ascii=False,
            ),
            file=sys.stderr,
            flush=True,
        )

    async def consume(self):
        async for event in self.backend.events():
            if event.event in ("Silence", "Standby"):
                continue
            if self.visual:
                if event.event != "gap":
                    self.latest = event
                continue
            raw = event.raw or ""
            candidate = (
                event.event in ("Response", "Observe")
                and any(term in raw for term in ("已加载", "加载完成", "加载完毕"))
                and not any(
                    term in raw for term in ("未", "失败", "重试", "加载中", "尚未")
                )
            )
            self.trace(
                event.event,
                generation=event.generation,
                frame=event.frame,
                pts_ms=event.pts_ms,
                candidate=candidate,
                fixture_response=raw,
            )
            self.latest = event if candidate else None

    def change(self, guard):
        self.latest = None
        self.recent.clear()
        self.scheduler = ChunkScheduler(10, 200)
        if guard.stopped.is_set():
            self.run(self.backend.cancel(self.backend.command.generation))
            return
        self.run(
            self.backend.instruct(
                UserCommand(
                    guard.generation,
                    f"打开供应商 {guard.target} 的报价，出现重试提示就告诉我。"
                    if self.visual
                    else f"观察供应商 {guard.target} 的报价是否加载完成。加载状态改变时只报告新的状态文字。",
                    stream_system=SYSTEM if self.visual else None,
                )
            )
        )

    async def sample(self, window):
        if self.backend.fault:
            raise self.backend.fault
        now = (time.monotonic_ns() - self.origin) // 1_000_000
        last = self.scheduler.last
        if last and now - last.pts_ms < 75:
            return
        image = pixels(window.contentView())
        frame = Frame(
            self.frame,
            now,
            image,
            window=window.windowNumber(),
            scale=window.backingScaleFactor(),
        )
        self.recent[frame.frame] = frame
        if len(self.recent) > 24:
            self.recent.popitem(last=False)
        self.frame += 1
        for chunk in self.scheduler.push(frame):
            await self.backend.append(chunk)

    def poll(self, window, guard):
        self.run(self.sample(window))
        event, self.latest = self.latest, None
        if self.visual:
            return event
        if event is None:
            return False
        return (
            event.generation == guard.generation
            and event.window == window.windowNumber()
        )

    def close(self):
        self.run(self.backend.cancel(self.backend.command.generation))
        try:
            self.run(self.backend.close())
            self.run(self.consumer)
        finally:
            self.loop.close()
