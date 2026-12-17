"""Paced 30 FPS RFQ playback. --full selects the protocol in INIT section 6."""

import argparse
import asyncio
import errno
import json
import os
import platform
import subprocess
import time
from dataclasses import replace
from importlib.metadata import version
from pathlib import Path

from PIL import ImageDraw

from helljumper.cli import percentile
from helljumper.contracts import SessionConfig, UserCommand
from helljumper.models.weights import MANIFEST
from helljumper.streaming.backend import Backend
from helljumper.streaming.scheduler import ChunkScheduler
from helljumper.streaming.sources import synthetic, timed

MATRIX = (
    [(10, 200)] + [(i, 1000) for i in (1, 4, 5, 8, 10)] + [(10, i) for i in (500, 100)]
)


def environment():
    from Foundation import NSProcessInfo

    def read(*args):
        return subprocess.check_output(args, text=True).strip()

    return {
        "time": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "model": read("/usr/sbin/sysctl", "-n", "hw.model"),
        "chip": read("/usr/sbin/sysctl", "-n", "machdep.cpu.brand_string"),
        "ram_bytes": int(read("/usr/sbin/sysctl", "-n", "hw.memsize")),
        "macos": platform.mac_ver()[0],
        "mlx": version("mlx"),
        "mlx_vlm": version("mlx-vlm"),
        "power": read("/usr/bin/pmset", "-g", "batt").splitlines()[0],
        "thermal_state": int(NSProcessInfo.processInfo().thermalState()),
        "load_average": os.getloadavg(),
    }


def frames(seconds, dynamic=True):
    for i in range(0, seconds, 5):
        for frame in synthetic(seed=0, duration_ms=min(5, seconds - i) * 1000):
            n = i * 30 + frame.frame
            image = frame.pixels
            if dynamic:
                image = image.copy()
                draw = ImageDraw.Draw(image)
                # Continuous progress indicator underneath the heading.
                x = 30 + (n * 4) % 505
                draw.rounded_rectangle((x, 70, x + 72, 76), radius=3, fill="#1264db")
            yield replace(frame, pixels=image, frame=n, pts_ms=i * 1000 + frame.pts_ms)


async def run(fps, ms, repeat, full, bits, dynamic=True, reuse=False):
    warmup, duration = (60, 600) if full else (0, 5)
    scheduler = ChunkScheduler(fps, ms)
    name = "efficientstream-mlx"
    backend = Backend(name, bits=bits, reuse_visual=reuse)
    await backend.start(SessionConfig(f"cadence-{fps}-{ms}-{repeat}"))
    await backend.instruct(
        UserCommand(
            1, "观察供应商 B 的报价是否加载完成。加载状态改变时只报告新的状态文字。"
        )
    )
    updates, queue, generated = [], [], []
    dropped = encoded = reused = 0
    first_signal = None

    async def consume():
        nonlocal dropped, encoded, reused, first_signal
        async for e in backend.events():
            if e.start_ms < warmup * 1000:
                continue
            if e.event == "gap":
                dropped += 1
                continue
            updates.append(e.metrics["update_ms"])
            queue.append(e.metrics["queue_ms"])
            encoded += e.metrics["encoded_frames"]
            reused += e.metrics["reused_frames"]
            if first_signal is None and e.event in ("Response", "Observe"):
                first_signal = {"pts_ms": e.pts_ms, "fixture_response": e.raw}
            if e.metrics["generated_tokens"] > 1:
                generated.append(e.metrics["update_ms"])

    task = asyncio.create_task(consume())
    before = environment() if full else None
    next_report = 10
    start = time.monotonic()
    try:
        async for f in timed(frames(warmup + duration, dynamic)):
            if full and f.pts_ms >= next_report * 1000:
                print(
                    f"{fps} FPS {ms} ms #{repeat} elapsed={next_report}s measured_updates={len(updates)} dropped={dropped} encoded={encoded} reused={reused}",
                    flush=True,
                )
                next_report += 30
            for chunk in scheduler.push(f):
                await backend.append(chunk)
        for chunk in scheduler.finish():
            await backend.append(chunk)
    finally:
        try:
            await backend.close()
        finally:
            await task
    total = len(updates) + dropped
    elapsed = time.monotonic() - start
    if total != duration * 1000 // ms:
        raise RuntimeError(f"Incorrect chunk count {total}")
    return {
        "environment_start": before,
        "environment_end": environment() if full else None,
        "input_size": [640, 360],
        "model": name,
        "source": "animated" if dynamic else "static",
        "reuse_visual": reuse,
        "encoded_frames": encoded,
        "queue_first_half_p95_ms": percentile(queue[: len(queue) // 2], 0.95),
        "queue_second_half_p95_ms": percentile(queue[len(queue) // 2 :], 0.95),
        "revision": MANIFEST[name]["revision"],
        "bits": bits,
        "fps": fps,
        "chunk_ms": ms,
        "repeat": repeat,
        "warmup_s": warmup,
        "duration_s": duration,
        "wall_s": round(elapsed, 3),
        "updates": len(updates),
        "dropped": dropped,
        "drop_fraction": round(dropped / total, 5) if total else None,
        "encoded_fps": round(encoded / duration, 2),
        "consumed_fps": round((encoded + reused) / duration, 2),
        "reused_frames": reused,
        "first_signal": first_signal,
        "p50_ms": percentile(updates, 0.5),
        "p95_ms": percentile(updates, 0.95),
        "queue_p95_ms": percentile(queue, 0.95),
        "generation_updates_ms": generated,
    }


async def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("directory", type=Path)
    parser.add_argument("--full", action="store_true")
    parser.add_argument("--bits", type=int, choices=(4, 8, 16), default=16)
    parser.add_argument("--chunk-ms", type=int, choices=(1000, 500, 200, 100))
    parser.add_argument("--static", action="store_true")
    parser.add_argument("--reuse-visual", action="store_true")
    parser.add_argument(
        "--report",
        action="store_true",
        help="Update the output directory README after each full animated BF16 trial",
    )
    args = parser.parse_args()
    if args.report and (
        not args.full or args.static or args.reuse_visual or args.bits != 16
    ):
        parser.error("--report requires full animated BF16 trials without visual reuse")
    args.directory.mkdir(exist_ok=True, parents=True)
    for fps, ms in MATRIX:
        for repeat in range(3 if args.full else 1):
            if args.chunk_ms and ms != args.chunk_ms:
                continue
            label = "full" if args.full else "short"
            label += ("-static" if args.static else "-animated") + (
                "-reuse" if args.reuse_visual else "-encode"
            )
            path = args.directory / f"{label}-{args.bits}-{fps}-{ms}-{repeat}.json"
            if path.exists():
                continue
            print("Starting", path, flush=True)
            result = await run(
                fps,
                ms,
                repeat,
                args.full,
                args.bits,
                not args.static,
                args.reuse_visual,
            )
            while True:
                try:
                    path.with_suffix(".tmp").write_text(
                        json.dumps(result, indent=2) + "\n"
                    )
                    path.with_suffix(".tmp").replace(path)
                    if args.report:
                        if __package__:
                            from .cadence_report import report
                        else:
                            from cadence_report import report
                        report(args.directory)
                    break
                except OSError as exc:
                    if exc.errno != errno.ENOSPC:
                        raise
                    print(
                        f"Disk full. Retaining {path.name} and retrying in 60s.",
                        flush=True,
                    )
                    await asyncio.sleep(60)
            print(fps, ms, result["p95_ms"], result["dropped"], flush=True)


if __name__ == "__main__":
    asyncio.run(main())
