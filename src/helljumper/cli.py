import argparse
import asyncio
import json
import math
import resource
import sys
import time
import uuid
from contextlib import aclosing
from pathlib import Path

from .contracts import SessionConfig, UserCommand
from .diagnostics import diagnostic
from .models.weights import BACKENDS, DEFAULT_OBSERVER, MANIFEST, MINICPM, verify
from .streaming.backend import Backend
from .streaming.scheduler import ChunkScheduler
from .streaming.sources import replay, synthetic, timed


def emit(data):
    print(json.dumps(data, ensure_ascii=False, separators=(",", ":")), flush=True)


def parser():
    p = argparse.ArgumentParser(prog="helljumper")
    commands = p.add_subparsers(dest="command", required=True)
    commands.add_parser("doctor")
    duplex = commands.add_parser(
        "duplex", help="Read-only OpenBMB MiniCPM-o duplex video stream"
    )
    source = duplex.add_mutually_exclusive_group(required=True)
    source.add_argument(
        "--video",
        type=Path,
        help="Local video, decoded in order without dropping backlog",
    )
    source.add_argument("--window", type=int, help="Live Mac window ID")
    duplex.add_argument(
        "--capture-fps",
        type=int,
        help="Limit live ScreenCaptureKit delivery independently of model sampling",
    )
    duplex.add_argument("--region", type=int, nargs=4, metavar=("X", "Y", "W", "H"))
    samples = duplex.add_mutually_exclusive_group()
    samples.add_argument(
        "--fps", type=int, default=1, help="Frame samples per one-second duplex unit"
    )
    samples.add_argument(
        "--all-frames",
        action="store_true",
        help="Pass every decoded video frame in its one-second unit",
    )
    duplex.add_argument(
        "--audio-wav", type=Path, help="Aligned 16 kHz mono PCM16 input for --video"
    )
    duplex.add_argument(
        "--seconds", type=float, default=60, help="Live capture duration"
    )
    duplex.add_argument(
        "--instruction",
        default="Streaming Omni Conversation. Answer the user's question about the visible screen briefly.",
    )
    duplex.add_argument(
        "--question", help="Submit one final text-only follow-up to the same session"
    )
    assist = commands.add_parser(
        "assist", help="Send a selected window to a configured visual planner"
    )
    assist.add_argument("--window", type=int, required=True)
    assist.add_argument(
        "--focus",
        action="store_true",
        help="Activate the selected window once before capture starts",
    )
    assist.add_argument(
        "--background",
        action="store_true",
        help="Allow window-scoped AX and PID-directed input while another application is foreground",
    )
    assist.add_argument(
        "--input-transport",
        choices=("quartz", "ax"),
        default="quartz",
        help="Real event posting (default) or explicit accessibility actions",
    )
    assist.add_argument("--instruction")
    assist.add_argument(
        "--voice-model",
        type=Path,
        help="Enable microphone using local whisper.cpp weights",
    )
    assist.add_argument("--language", default="zh")
    assist.add_argument(
        "--config",
        type=Path,
        default=Path("helljumper.toml") if Path("helljumper.toml").is_file() else None,
    )
    assist.add_argument("--decision-model")
    assist.add_argument("--observer", choices=BACKENDS)
    assist.add_argument("--decision-provider", choices=["codex", "openai"])
    assist.add_argument(
        "--mode", choices=["stream", "planner", "hybrid"], default="stream"
    )
    assist.add_argument(
        "--start-only",
        action="store_true",
        help="Start live video and obtain the first real state-only plan, then stop before posting input",
    )
    assist.add_argument("--max-calls", type=int)
    assist.add_argument(
        "--compact",
        action="store_true",
        help="Use INT8 tied embeddings with EfficientStream --bits 4",
    )
    assist.add_argument(
        "--bits",
        type=int,
        choices=(4, 8, 16),
        help="Explicit observer language linear precision",
    )
    assist.add_argument(
        "--max-pixels",
        type=int,
        choices=(230400, 518400, 921600, 2073600),
        default=230400,
    )
    assist.add_argument(
        "--capture-width",
        type=int,
        default=1280,
        help="Maximum width of the actual window video frames",
    )
    assist.add_argument(
        "--seconds",
        type=float,
        default=120,
        help="Maximum wall time for this window session",
    )
    assist.add_argument(
        "--record-model-text",
        action="store_true",
        help="Include actual observer text and comparison output in local logs",
    )
    assist.add_argument(
        "--review-dir",
        type=Path,
        help="Save local decision screenshots and evidence for this session",
    )
    assist.add_argument(
        "--execute",
        action="store_true",
        help="Allow real input through the explicitly selected transport",
    )
    commands.add_parser("windows")
    locate = commands.add_parser("locate")
    locate.add_argument("--window", type=int, required=True)
    locate.add_argument("--label", required=True)
    locate.add_argument("--source", choices=("auto", "ax", "ocr"), default="auto")
    locate.add_argument("--role", help="Require an exact AX role, e.g. AXCheckBox")
    locate.add_argument(
        "--press",
        action="store_true",
        help="Press one exact enabled AX match in the focused window",
    )
    action = commands.add_parser("input")
    action.add_argument("--window", type=int, required=True)
    operation = action.add_mutually_exclusive_group(required=True)
    operation.add_argument("--focus", action="store_true")
    operation.add_argument("--focus-document", action="store_true")
    operation.add_argument(
        "--shortcut",
        choices=(
            "find",
            "location",
            "escape",
            "tab",
            "back_tab",
            "next_tab",
            "page_up",
            "page_down",
        ),
    )
    operation.add_argument(
        "--scroll",
        choices=("up", "down"),
        help="Scroll one page in the selected foreground window",
    )
    operation.add_argument(
        "--text-stdin",
        action="store_true",
        help="Insert printable text into the focused AX selection",
    )
    watch = commands.add_parser("watch")
    benches = commands.add_parser("bench").add_subparsers(dest="bench", required=True)
    replay = benches.add_parser("replay")
    compare = benches.add_parser("compare")
    for sub in (watch, replay, compare):
        source = sub.add_mutually_exclusive_group(required=sub is not watch)
        source.add_argument("--fixture", choices=["quote"])
        source.add_argument("--video", type=Path)
        if sub is watch:
            source.add_argument(
                "--window",
                type=int,
                help="ScreenCaptureKit window ID (default main display)",
            )
            sub.add_argument(
                "--seconds", type=float, help="Stop after this many seconds"
            )
        else:
            sub.add_argument(
                "--fast",
                action="store_true",
                help="Offline sequential playback without clock pacing",
            )
        sub.add_argument("--bits", type=int, choices=(16, 8, 4))
        sub.add_argument(
            "--compact",
            action="store_true",
            help="Use INT8 tied embeddings with EfficientStream --bits 4",
        )
        sub.add_argument("--reuse-visual", action="store_true")
        sub.add_argument(
            "--max-pixels",
            type=int,
            choices=(230400, 518400, 921600, 2073600),
            default=230400,
        )
        sub.add_argument("--fps", type=int)
        sub.add_argument("--chunk-ms", type=int)
        sub.add_argument("--seed", type=int, default=0)
        sub.add_argument(
            "--instruction",
            default="等报价单加载完成，打开供应商 B 的报价。如果出现重试提示，先告诉我",
        )
        if sub is not compare:
            sub.add_argument(
                "--backend",
                choices=BACKENDS,
                default=DEFAULT_OBSERVER,
            )
        else:
            sub.add_argument("--baseline", choices=BACKENDS, required=True)
            sub.add_argument("--candidate", choices=BACKENDS, required=True)
    return p


def percentile(values, p):
    return sorted(values)[math.ceil(len(values) * p) - 1] if values else None


async def run(args, name):
    # Comparison runs keep a common cadence even with two different backends.
    mini = name == MINICPM or MINICPM in (
        getattr(args, "baseline", None),
        getattr(args, "candidate", None),
    )
    fps = args.fps if args.fps is not None else (1 if mini else 10)
    chunk_ms = args.chunk_ms if args.chunk_ms is not None else (1000 if mini else 200)
    schedule = ChunkScheduler(fps, chunk_ms, immediate=mini and fps * chunk_ms == 1000)
    live = not (args.fixture or args.video)
    fast = getattr(args, "fast", False)
    limit = getattr(args, "seconds", None)
    if limit is not None and (limit <= 0 or not math.isfinite(limit)):
        raise ValueError("--seconds must be positive and finite")
    if live:
        if sys.platform != "darwin":
            raise ValueError("Live capture requires macOS. Use watch --fixture quote.")
        from .platforms.macos.capture import capture

        source = capture(fps, args.window)
    else:
        source = timed(
            synthetic(args.seed) if args.fixture else replay(args.video), fast
        )
    backend = Backend(
        name,
        bits=args.bits,
        max_pixels=args.max_pixels,
        reuse_visual=args.reuse_visual,
        compact=args.compact,
    )
    config = SessionConfig(uuid.uuid4().hex)
    await backend.start(config)
    await backend.instruct(UserCommand(1, args.instruction))
    clock = time.monotonic()
    updates, queue = [], []
    encoded = reused = 0
    frames = sampled = complete = dropped = 0

    async def consume():
        nonlocal dropped, encoded, reused
        async for event in backend.events():
            if event.event == "gap":
                dropped += 1
            else:
                updates.append(event.metrics["update_ms"])
                queue.append(event.metrics["queue_ms"])
                encoded += event.metrics.get("encoded_frames", 0)
                reused += event.metrics.get("reused_frames", 0)
            if args.command == "bench" or event.event not in ("Silence", "Standby"):
                emit(event.record())

    async def submit(chunks):
        nonlocal sampled, complete
        for chunk in chunks:
            sampled += len(chunk.frames)
            complete += int(chunk.complete)
            await backend.append(chunk)
            if fast:
                await backend.drain()

    consumer = asyncio.create_task(consume())
    try:
        async with aclosing(source):
            timer = asyncio.timeout(limit)
            try:
                async with timer:
                    async for frame in source:
                        frames += 1
                        await submit(schedule.push(frame))
            except TimeoutError:
                if not timer.expired():
                    raise
            await submit(schedule.finish())
            if not frames:
                raise ValueError("No frames received")
    except BaseException:
        schedule.cancel()
        await backend.cancel(1)
        raise
    finally:
        try:
            await backend.close()
        finally:
            await consumer
    elapsed = time.monotonic() - clock
    return {
        "event": "summary",
        "session": config.session,
        "backend": name,
        "source": "live" if live else args.fixture or "video",
        "mode": "offline" if fast else "paced",
        "fps": fps,
        "chunk_ms": chunk_ms,
        "seed": args.seed if args.fixture else None,
        "input_frames": frames,
        "sampled_frames": sampled,
        "complete_chunks": complete,
        "updates": len(updates),
        "max_pixels": args.max_pixels,
        "reuse_visual": args.reuse_visual,
        "encoded_frames": encoded,
        "reused_frames": reused,
        "encoded_fps": round(encoded / elapsed, 3),
        "queue_p95_ms": percentile(queue, 0.95),
        "dropped_chunks": dropped,
        "elapsed_s": round(elapsed, 4),
        "update_p50_ms": percentile(updates, 0.5),
        "update_p95_ms": percentile(updates, 0.95),
        "process_peak_bytes": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        * (1 if sys.platform == "darwin" else 1024),
        "revision": MANIFEST.get(name, {}).get("revision"),
        "language_linear_bits": backend.bits,
        "compact": backend.compact,
        "actions": 0,
    }


async def execute(args):
    if args.command == "duplex":
        from .streaming.duplex import observe

        await observe(args, emit)
    elif args.command == "assist":
        if sys.platform != "darwin" or args.window <= 0:
            raise ValueError("assist requires one Mac window ID")
        from .harness.assist import assist

        await assist(args, emit)
    elif args.command == "doctor":
        emit(diagnostic())
    elif args.command in ("windows", "locate", "input"):
        if sys.platform != "darwin":
            raise ValueError("Native window commands require macOS")
        from .platforms.macos.desktop import locate, window_action, windows

        if args.command == "input":
            text = sys.stdin.readline().rstrip("\r\n") if args.text_stdin else None
            emit(
                await window_action(
                    args.window,
                    focus=args.focus,
                    document=args.focus_document,
                    shortcut=args.shortcut,
                    scroll=args.scroll,
                    text=text,
                )
            )
        elif args.command == "windows":
            for w, name in windows():
                emit({"window": w.number, "app": name, "bounds": w.bounds})
        else:
            result = await locate(
                args.window, args.label, args.source, args.press, args.role
            )
            emit(result)
            if (
                result["status"] not in ("located", "sent")
                or result.get("verified_change") is False
            ):
                raise SystemExit(1)
    elif getattr(args, "bench", None) == "compare":
        if args.baseline == args.candidate:
            raise ValueError("Choose two different backends")
        for name in (args.baseline, args.candidate):
            verify(name)
        results = [await run(args, name) for name in (args.baseline, args.candidate)]
        emit({"event": "comparison", "runs": results})
    else:
        emit(await run(args, args.backend))


def main():
    try:
        asyncio.run(execute(parser().parse_args()))
    except KeyboardInterrupt:
        return 130
    except ModuleNotFoundError as e:
        print(f"Missing {e.name}. Install the macos or mlx extra.", file=sys.stderr)
        return 2
    except (ValueError, RuntimeError, OSError, ImportError, LookupError) as e:
        print(f"helljumper: {e}", file=sys.stderr)
        return 2
