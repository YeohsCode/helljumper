"""Run the five quote scenarios through ScreenCaptureKit and the streaming backend."""

import argparse
import asyncio
import hashlib
import json
import time
from collections import deque
from contextlib import aclosing, redirect_stdout
from dataclasses import replace
from pathlib import Path

import AppKit as A
import objc
from app import Fixture
from visual import VisualTask

from helljumper.contracts import SessionConfig, UserCommand
from helljumper.harness.vision import SYSTEM
from helljumper.models.weights import MANIFEST
from helljumper.platforms.macos.capture import capture
from helljumper.streaming.backend import Backend
from helljumper.streaming.scheduler import ChunkScheduler
from helljumper.streaming.sources import quote_layout


def cases(n):
    normal, retries = [], []
    seed = 0
    while len(normal) < n or len(retries) < n:
        (retries if quote_layout(seed)[1] else normal).append(seed)
        seed += 1
    for i in range(n):
        for case in ("open", "retarget", "stop", "unchanged", "retry"):
            yield case, (retries if case == "retry" else normal)[i]


async def predict(fixture, backend, case):
    window = fixture.window
    task = VisualTask(window)
    guard = task.task.guard
    scheduler = ChunkScheduler(10, 200)
    recent = deque(maxlen=60)
    updates = []
    events = []
    origin = None
    ready = changed = False
    generation = backend.command.generation

    async def instruct():
        nonlocal generation
        generation += 1
        await backend.instruct(
            UserCommand(
                generation,
                f"打开供应商 {guard.target} 的报价，出现重试提示就告诉我。",
                stream_system=SYSTEM,
            )
        )

    await instruct()
    start = time.monotonic_ns()
    stream = capture(10, window.windowNumber(), max_width=1280)
    try:
        async with aclosing(stream), asyncio.timeout(12):
            async for frame in stream:
                if origin is None:
                    origin = time.monotonic()
                elapsed = time.monotonic() - origin
                if elapsed >= 5:
                    break
                if not changed and case in ("retarget", "stop") and elapsed >= 0.7:
                    changed = True
                    task.task.change("C" if case == "retarget" else None)
                    events.append(
                        {"result": "cancelled", "at_ms": round(1000 * elapsed)}
                    )
                    await backend.cancel(generation)
                    scheduler = ChunkScheduler(10, 200)
                    recent.clear()
                    if case == "retarget":
                        await instruct()
                if (
                    not ready
                    and case != "unchanged"
                    and elapsed * 1000 >= fixture.delay
                ):
                    fixture.ready_(None)
                    ready = True
                if guard.stopped.is_set():
                    if (
                        case == "stop"
                        and ready
                        and elapsed > fixture.delay / 1000 + 0.25
                    ):
                        break
                    continue
                # SCK includes the macOS title bar. Project to the content view.
                w, h = window.contentView().bounds().size
                width, height = frame.pixels.size
                body = round(width * h / w)
                if not 0 <= height - body <= round(100 * frame.scale):
                    raise RuntimeError("Window capture geometry changed")
                frame = replace(
                    frame, pixels=frame.pixels.crop((0, height - body, width, height))
                )
                recent.append(frame)
                for chunk in scheduler.push(frame):
                    await backend.append(chunk)
                while not backend.outbox.empty():
                    event = backend.outbox.get_nowait()
                    if event.generation != generation:
                        continue
                    updates.append({**event.record(), "response": event.raw})
                    if event.event == "gap":
                        continue
                    source = next((f for f in recent if f.frame == event.frame), None)
                    result = task.apply(
                        replace(event, generation=guard.generation), source, frame
                    )
                    if result["result"] != "wait":
                        events.append(dict(result, observed_ns=time.monotonic_ns()))
                if guard.stopped.is_set():
                    break
    finally:
        await backend.cancel(generation)
        await backend.drain()
    if not any(u["event"] != "gap" for u in updates) and case != "stop":
        raise RuntimeError("No model updates during capture")
    if case == "unchanged" and not events:
        events.append({"result": "wait"})
    return {
        "events": events,
        "updates": updates,
        "elapsed_ms": (time.monotonic_ns() - start) / 1e6,
        "capture_frames": frame.frame + 1,
    }


async def run(args):
    app = A.NSApplication.sharedApplication()
    app.setActivationPolicy_(A.NSApplicationActivationPolicyAccessory)
    app.finishLaunching()
    args.directory.mkdir(exist_ok=True, parents=True)
    name = args.backend
    root = Path(__file__).resolve().parents[2]
    files = [
        *root.joinpath("src/helljumper").rglob("*.py"),
        *Path(__file__).parent.glob("*.py"),
    ]
    code = hashlib.sha256(b"".join(p.read_bytes() for p in sorted(files))).hexdigest()
    config = {
        "backend": name,
        "revision": MANIFEST[name]["revision"],
        "code": code,
        "source": "ScreenCaptureKit",
        "bits": args.bits,
        "protocol": "stream-v1",
    }
    stamp = args.directory / "protocol.txt"
    if stamp.exists():
        if json.loads(stamp.read_text()) != config:
            raise ValueError("Code or model changed. Start a new output directory.")
    elif any(args.directory.iterdir()):
        raise ValueError("Use a new output directory")
    else:
        stamp.write_text(json.dumps(config))
    backend = Backend(name, bits=args.bits)
    await backend.start(SessionConfig("quote", capacity=3))
    try:
        for case, seed in cases(args.count):
            stem = args.directory / f"{case}-{seed}"
            if stem.with_suffix(".json").exists():
                continue
            with (
                objc.autorelease_pool(),
                stem.with_suffix(".truth").open("w") as truth,
                redirect_stdout(truth),
            ):
                fixture = Fixture.alloc().init()
                fixture.manual_clock = True
                fixture.start_(seed)
                fixture.window.setHasShadow_(False)
                fixture.window.orderBack_(None)
                A.NSRunLoop.currentRunLoop().runUntilDate_(
                    A.NSDate.dateWithTimeIntervalSinceNow_(0.15)
                )
                try:
                    result = await predict(fixture, backend, case)
                finally:
                    fixture.window.setDelegate_(None)
                    fixture.window.close()
            data = dict(case=case, seed=seed, **config, **result)
            stem.with_suffix(".tmp").write_text(json.dumps(data, ensure_ascii=False))
            stem.with_suffix(".tmp").replace(stem.with_suffix(".json"))
            print(
                case,
                seed,
                len(result["updates"]),
                [e["result"] for e in result["events"]],
                flush=True,
            )
    finally:
        await backend.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("directory", type=Path)
    parser.add_argument("--count", type=int, default=30)
    parser.add_argument("--bits", type=int, choices=(4, 8, 16), default=16)
    parser.add_argument(
        "--backend", choices=tuple(MANIFEST), default="efficientstream-mlx"
    )
    asyncio.run(run(parser.parse_args()))
