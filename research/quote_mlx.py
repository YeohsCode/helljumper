"""Run the quote fixture with an independent macOS memory guard. Use --full for five seconds and a final question."""

import json
import os
import resource
import subprocess
import sys
import threading
import time

from helljumper.platforms.macos.memory import (
    LOAD_BUDGET,
    physical_bytes,
    require_headroom,
    snapshot,
    unused_bytes,
)


def emit(**data):
    print(json.dumps(data, ensure_ascii=False), flush=True)


def infer(full):
    from helljumper.models.weights import MANIFEST, verify

    name = "efficientstream-mlx"
    path = verify(name)
    import mlx.core as mx

    from helljumper.contracts import UserCommand
    from helljumper.models.efficientstream_mlx import Engine
    from helljumper.streaming.scheduler import ChunkScheduler
    from helljumper.streaming.sources import synthetic

    if full:
        mx.set_cache_limit(128 * 1024**2)
    start = time.monotonic()
    engine = Engine(name, path, 8000)
    emit(
        backend=name,
        revision=MANIFEST[name]["revision"],
        event="loaded",
        load_s=round(time.monotonic() - start, 3),
        unused_bytes=unused_bytes(),
        peak_rss=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
    )
    schedule = ChunkScheduler(10, 200)
    command = UserCommand(1, "观察供应商 B 的报价是否加载完成。")
    cache = tuple(engine.cache)

    def chunks():
        for frame in synthetic(seed=0, duration_ms=5000 if full else 1201):
            if full or frame.pts_ms >= 800:
                yield from schedule.push(frame)
        if full:
            yield from schedule.finish()

    origin = time.monotonic()
    for chunk in chunks():
        if full:
            time.sleep(max(0, origin + chunk.end_ms / 1000 - time.monotonic()))

        before = engine.kv[0].offset
        carried = sum(c[1] is not None for c in engine.recurrent)
        tic = time.monotonic()
        state, raw, metrics = engine.update(chunk, command, threading.Event())
        elapsed = time.monotonic() - tic
        emit(
            backend=name,
            start_ms=chunk.start_ms,
            end_ms=chunk.end_ms,
            frames=[f.frame for f in chunk.frames],
            state=state,
            fixture_response=raw,
            kv_before=before,
            recurrent_before=carried,
            same_cache=all(a is b for a, b in zip(cache, engine.cache, strict=True)),
            elapsed_ms=round(elapsed * 1000, 3),
            metrics=metrics,
            peak_rss=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
        )

    if full:
        question = (
            "请根据视频最后的画面直接回答：报价单当前是什么加载状态？"
            "供应商 B 这一行的打开按钮是否可用？请给出画面中的状态文字和按钮颜色作为依据。看不清就说看不清。"
        )
        before = engine.kv[0].offset
        tic = time.monotonic()
        answer = engine.stream_question(question)
        emit(
            event="question",
            backend=name,
            question=question,
            answer=answer,
            kv_before=before,
            kv_after=engine.kv[0].offset,
            elapsed_ms=round((time.monotonic() - tic) * 1000, 3),
            peak_rss=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
            metal_peak_bytes=mx.get_peak_memory(),
        )


def guarded(script=__file__, reserve=LOAD_BUDGET):
    require_headroom(reserve=reserve)
    total = physical_bytes()
    first = peak = snapshot()
    initial = minimum = first.unused
    max_pressure = first.pressure
    count = 0
    env = dict(os.environ, HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1")
    with subprocess.Popen(
        [sys.executable, script, "--worker", *sys.argv[1:]], env=env
    ) as p:
        try:
            while p.poll() is None:
                current = snapshot()
                if current.unused < minimum:
                    minimum = current.unused
                    peak = current
                max_pressure = max(max_pressure, current.pressure)
                count += 1
                if not current.allows():
                    raise RuntimeError(
                        f"Memory guard stopped inference (pressure={current.pressure}, "
                        f"free + speculative={current.unused} bytes, "
                        f"headroom after margins={current.headroom} bytes)"
                    )
                time.sleep(0.04)
        finally:
            if p.poll() is None:
                p.terminate()
                p.wait()
            emit(
                event="memory",
                samples=count,
                total_bytes=total,
                initial_free_plus_speculative_bytes=initial,
                min_free_plus_speculative_bytes=minimum,
                peak_nonfree_including_cache_percent=round(
                    100 * (1 - minimum / total), 2
                ),
                file_backed_bytes_at_min_free=peak.file_backed,
                inactive_file_floor_bytes_at_min_free=peak.inactive_file_floor,
                max_pressure_level=max_pressure,
                exit_code=p.returncode,
            )
    return p.returncode


if __name__ == "__main__":
    if sys.argv[1:2] == ["--worker"]:
        infer("--full" in sys.argv)
    else:
        raise SystemExit(guarded())
