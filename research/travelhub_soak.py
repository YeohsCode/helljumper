"""Wall-clock load test. Cycle a real recording at its original receipt cadence."""

import argparse
import asyncio
import hashlib
import json
import time
from pathlib import Path

from helljumper.contracts import Frame, SessionConfig, UserCommand, VideoChunk
from helljumper.models.weights import MANIFEST, MINICPM
from helljumper.platforms.macos.memory import snapshot
from helljumper.provenance import execution_manifest
from helljumper.streaming.backend import Backend
from helljumper.streaming.scheduler import ChunkScheduler

from .travelhub_matrix import MODEL, QUESTIONS, load_case


async def configure_study(backend, brief):
    def configure():
        backend.engine.profile_stages = True
        backend.engine.brief_comparison = brief

    await asyncio.get_running_loop().run_in_executor(backend.worker, configure)


async def run(args, out):
    def emit(**data):
        print(json.dumps(data, ensure_ascii=False), file=out, flush=True)

    log = (args.folder / "events.jsonl").read_bytes()
    records = list(map(json.loads, log.splitlines()))
    rows = [r for r in records if r["kind"] == "frame"]
    if (
        records[-1].get("status") != "awaiting_review"
        or len(rows) < 3
        or rows[0]["ms"] != 0
        or any(
            r["frame"] != i + 1 or (i and r["ms"] <= rows[i - 1]["ms"])
            for i, r in enumerate(rows)
        )
    ):
        raise ValueError("Need an intact, completed recording")
    frames = [load_case(args.folder, r) for r in rows]
    period = frames[-1].pts_ms + round(frames[-1].pts_ms / (len(frames) - 1))
    model = MINICPM if args.minicpm else MODEL
    backend = Backend(model, bits=4, compact=not args.minicpm)
    scheduler = backend.scheduler(4, 500) if args.default_sampling else None
    if args.study_fps:
        scheduler = ChunkScheduler(
            args.study_fps, 1000 // args.study_fps, immediate=True
        )
        args.seconds = period / 1000
    emit(
        recording=hashlib.sha256(log).hexdigest(),
        period_ms=period,
        seconds=args.seconds,
        probe_ms=args.probe_ms,
        question=QUESTIONS["text"] if args.probe_ms else None,
        bits=4,
        compact=not args.minicpm,
        backend=model,
        sampling=vars(scheduler).copy() if scheduler else None,
        capacity=2,
        study_fps=args.study_fps,
        brief_comparison=args.brief_comparison,
        script_sha256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        provenance=execution_manifest(Path.cwd(), MANIFEST[model]),
    )
    emit(memory=vars(snapshot()), stage="before_load")
    began = time.monotonic()
    await backend.start(SessionConfig("travelhub-soak", capacity=2))
    if args.study_fps:
        await configure_study(backend, args.brief_comparison)
    emit(
        load_ms=(time.monotonic() - began) * 1000,
        memory=vars(snapshot()),
        stage="loaded",
    )

    async def collect():
        due = args.probe_ms
        async for event in backend.events():
            emit(
                update=event.record(include_text=True),
                age_ms=round(1000 * (time.monotonic() - start)) - event.pts_ms,
            )
            if due and event.pts_ms >= due and event.event != "gap":
                due += args.probe_ms
                memory = await asyncio.to_thread(snapshot)
                try:
                    reply = await backend.query(
                        QUESTIONS["text"], event.frame, timeout=3
                    )
                except TimeoutError:
                    emit(timeout=True, minimum_frame=event.frame, memory=vars(memory))
                else:
                    emit(
                        query=reply,
                        minimum_frame=event.frame,
                        memory=vars(memory),
                        cache_age_ms=round(1000 * (time.monotonic() - start))
                        - reply["pts_ms"],
                    )

    await backend.instruct(
        UserCommand(
            1, "Observe the visible interface without predicting future actions."
        )
    )
    start = time.monotonic()
    consumer = asyncio.create_task(collect())
    pair = []
    sampled = []
    n = 0
    try:
        while True:
            cycle, index = divmod(n, len(frames))
            source = frames[index]
            pts = cycle * period + source.pts_ms
            if pts >= args.seconds * 1000:
                break
            await asyncio.sleep(max(0, start + pts / 1000 - time.monotonic()))
            n += 1
            frame = Frame(n, pts, source.pixels)
            if scheduler:
                for chunk in scheduler.push(frame):
                    await backend.append(chunk)
                    sampled.extend(f.frame for f in chunk.frames)
                continue
            pair.append(frame)
            if len(pair) == 2:
                await backend.append(
                    VideoChunk(pair[0].pts_ms, pts + 1, tuple(pair), True)
                )
                pair.clear()
        if scheduler:
            for chunk in scheduler.finish():
                await backend.append(chunk)
                sampled.extend(f.frame for f in chunk.frames)
        if pair:
            await backend.append(
                VideoChunk(pair[0].pts_ms, pair[0].pts_ms + 1, tuple(pair), False)
            )
        await asyncio.sleep(max(0, start + args.seconds - time.monotonic()))
        await backend.drain()
    finally:
        try:
            await backend.close()
        finally:
            await consumer
    emit(
        frames=n,
        sampled=sampled if scheduler else None,
        wall_s=time.monotonic() - start,
        memory=vars(snapshot()),
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("--minicpm", action="store_true")
    parser.add_argument(
        "--study-fps",
        type=int,
        choices=(1, 2),
        help="Profile one complete MiniCPM recording with immediate single frames",
    )
    parser.add_argument("--brief-comparison", action="store_true")
    parser.add_argument(
        "--default-sampling",
        action="store_true",
        help="Use the MiniCPM observer scheduler instead of forcing frame pairs",
    )
    parser.add_argument("--seconds", type=int, default=1800)
    parser.add_argument("--probe-ms", type=int, default=0)
    parser.add_argument("--out", type=Path, required=True)
    options = parser.parse_args()
    if options.study_fps and (not options.minicpm or options.default_sampling):
        parser.error("--study-fps requires --minicpm without --default-sampling")
    if options.brief_comparison and not options.study_fps:
        parser.error("--brief-comparison is restricted to the profiling study")
    if options.default_sampling and not options.minicpm:
        parser.error("--default-sampling requires --minicpm")
    if options.seconds <= 0 or options.probe_ms < 0:
        parser.error("Duration must be positive")
    with options.out.open("x") as out:
        try:
            asyncio.run(run(options, out))
        except BaseException as error:
            print(json.dumps({"failure": repr(error)}), file=out)
            raise
