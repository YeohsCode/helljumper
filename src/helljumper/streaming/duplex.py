"""Read-only video observation through the official MiniCPM-o duplex interface."""

import asyncio
import hashlib
import math
import time
import uuid
import wave
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack, aclosing, contextmanager
from functools import partial
from importlib.metadata import version

from ..models.minicpm_duplex import DuplexSession
from ..models.weights import MANIFEST, MINICPM
from .live import live_samples
from .scheduler import ChunkScheduler
from .sources import replay, timed


@contextmanager
def open_audio(path):
    try:
        with wave.open(str(path), "rb") as audio:
            if (audio.getframerate(), audio.getnchannels(), audio.getsampwidth()) != (
                16000,
                1,
                2,
            ) or not audio.getnframes():
                raise ValueError("Expected non-empty mono PCM16 WAV at 16 kHz")
            yield audio
    except (wave.Error, EOFError) as exc:
        raise ValueError("Invalid WAV stream") from exc


def audio_unit(audio):
    import numpy as np

    expected = min(16000, audio.getnframes() - audio.tell())
    part = audio.readframes(16000)
    if len(part) != expected * 2:
        raise ValueError("Truncated WAV stream")
    samples = np.frombuffer(part, dtype="<i2").astype(np.float32) / 32768
    return np.pad(samples, (0, 16000 - len(samples))), len(samples)


def digest(path):
    with path.open("rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest()


async def observe(args, publish):
    session_id = uuid.uuid4().hex

    def emit(event):
        publish({"session": session_id, **event})

    live = args.window is not None
    capture_stats = {}
    if not math.isfinite(args.seconds) or args.seconds <= 0:
        raise ValueError("Choose a positive duration")
    if not args.instruction.strip() or (
        args.question is not None and not args.question.strip()
    ):
        raise ValueError("Empty instruction or follow-up")
    if live:
        if args.all_frames:
            raise ValueError("--all-frames requires --video")
        if args.window <= 0 or args.audio_wav:
            raise ValueError("Use one window ID. WAV alignment requires --video")
        from ..platforms.macos.capture import capture

        source = capture(
            args.fps,
            args.window,
            region=args.region,
            capture_fps=args.capture_fps,
            stats=capture_stats,
        )
    else:
        if args.region is not None or args.capture_fps is not None:
            raise ValueError("--region and --capture-fps require --window")
        source = timed(replay(args.video), fast=True)
    loop = asyncio.get_running_loop()
    schedule = ChunkScheduler(
        args.fps,
        1000,
        keep_all=args.all_frames,
        immediate=args.fps == 1 and not args.audio_wav and not args.all_frames,
    )
    with ExitStack() as stack:
        wav = (
            stack.enter_context(open_audio(args.audio_wav)) if args.audio_wav else None
        )
        media = {
            k: digest(p)
            for k, p in (("video", args.video), ("wav", args.audio_wav))
            if p
        }
        worker = stack.enter_context(
            ThreadPoolExecutor(max_workers=1, thread_name_prefix="duplex")
        )

        async def call(fn, *a, **kw):
            return await loop.run_in_executor(worker, partial(fn, *a, **kw))

        started = time.monotonic()
        session = await call(DuplexSession, args.instruction, audio=wav is not None)
        stack.callback(session.close)
        emit(
            {
                "event": "duplex_start",
                "backend": "openbmb-duplex",
                "checkpoint": MANIFEST[MINICPM]["repo"],
                "revision": MANIFEST[MINICPM]["revision"],
                "runtime": "torch-mps-int4-llm-projections-bfloat16",
                "mps_allocated_bytes_after_load": session.mps_bytes,
                "state_tensors": session.tensors,
                "attention": session.stream.model.llm.config._attn_implementation,
                "packages": {
                    k: version(k)
                    for k in ("torch", "transformers", "mlx", "accelerate", "av")
                },
                "source": "window" if live else "offline",
                "capture_fps": args.capture_fps,
                "region": args.region,
                "sha256": media,
                "fps": None if args.all_frames else args.fps,
                "all_frames": args.all_frames,
                "unit_ms": 1000,
                "generate_audio": False,
                "instruction": args.instruction,
                "anchor_tokens": session.anchor_tokens,
                "load_ms": round(1000 * (time.monotonic() - started), 2),
            }
        )
        stats = {
            "received": 0,
            "submitted": 0,
            "units": 0,
            "committed": 0,
            "idle": 0,
            "backlog_stops": 0,
            "discontinuities": 0,
            "listens": 0,
            "responses": 0,
        }
        start = time.monotonic()
        queue = asyncio.Queue(maxsize=4 if live else 1)

        async def consume():
            while (item := await queue.get()) is not None:
                chunk, submitted_ns = item
                if chunk.reset:
                    stats["discontinuities"] += 1
                    raise RuntimeError(f"Duplex input discontinuity: {chunk.reset}")
                sound, n = audio_unit(wav) if wav else (None, 0)
                began_ns = time.monotonic_ns()
                event = await call(session.advance, chunk.frames, audio=sound)
                returned_ns = time.monotonic_ns()
                if live:
                    callback_ns = chunk.frames[-1].callback_ns
                    event.update(
                        callback_ns=callback_ns,
                        callback_to_queue_ms=round(
                            (submitted_ns - callback_ns) / 1e6, 3
                        ),
                        queue_ms=round((began_ns - submitted_ns) / 1e6, 3),
                        callback_to_output_ms=round(
                            (returned_ns - callback_ns) / 1e6, 3
                        ),
                    )
                stats["committed"] += len(chunk.frames)
                event.update(
                    audio_samples=n,
                    elapsed_ms=round((time.monotonic() - start) * 1000, 2),
                )
                stats["units"] += 1
                stats["listens"] += int(event["is_listen"])
                stats["responses"] += int(bool(event["response"]))
                emit(event)

        async def submit(chunks):
            for chunk in chunks:
                if live and queue.full():
                    stats["backlog_stops"] += 1
                    raise RuntimeError("Duplex inference backlog exceeded four units")
                await queue.put((chunk, time.monotonic_ns()))
                stats["submitted"] += len(chunk.frames)

        async def produce():
            if live:
                timer = asyncio.timeout(args.seconds)
                try:
                    async with (
                        timer,
                        aclosing(live_samples(source, lambda: schedule)) as samples,
                    ):
                        async for frame, _, chunks in samples:
                            if frame is not None:
                                stats["received"] += 1
                                stats["idle"] += int(frame.idle)
                            await submit(chunks)
                except TimeoutError:
                    if not timer.expired():
                        raise
            else:
                async with aclosing(source):
                    async for frame in source:
                        stats["received"] += 1
                        await submit(schedule.push(frame))
            await submit(schedule.finish())
            await queue.put(None)

        try:
            async with asyncio.TaskGroup() as group:
                group.create_task(consume())
                group.create_task(produce())
        except ExceptionGroup as errors:
            emit(dict(event="duplex_failed", **stats, **capture_stats, actions=0))
            raise RuntimeError(
                f"Duplex stream failed: {errors.exceptions[0]}"
            ) from errors
        if not stats["units"]:
            raise RuntimeError("No video units received")
        if wav and wav.tell() != wav.getnframes():
            raise ValueError("Audio extends beyond video units")
        if args.question:
            event = await call(session.advance, question=args.question)
            if live:
                event["callback_to_output_ms"] = round(
                    (time.monotonic_ns() - session.last.callback_ns) / 1e6, 3
                )
            event["question"] = args.question
            emit(event)
            stats["responses"] += int(bool(event["response"]))
        emit(
            dict(
                event="duplex_summary",
                **stats,
                **capture_stats,
                skipped_before_queue=stats["received"] - stats["submitted"],
                actions=0,
                unfinished=not session.stream.current_turn_ended,
                elapsed_s=round(time.monotonic() - start, 3),
            )
        )
