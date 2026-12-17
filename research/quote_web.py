"""Ask from the live Chromium stream at the first and last video updates."""

import io
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from PIL import Image
from quote_mlx import emit, guarded

from helljumper.contracts import Frame, UserCommand, VideoChunk
from helljumper.platforms.macos.memory import (
    GIB,
    require_headroom,
    snapshot,
)

# Reserve extra headroom for Chromium and the browser driver alongside MLX.
RESERVE = int(3.75 * GIB)


def wait_for_memory(reserve):
    deadline = time.monotonic() + 90
    while not snapshot().allows(reserve) and time.monotonic() < deadline:
        time.sleep(1)
    require_headroom(reserve=reserve)


def observe(worker):
    from playwright.sync_api import sync_playwright

    from helljumper.models.weights import MANIFEST, verify

    name = "efficientstream-mlx"
    path = verify(name)
    import mlx.core as mx

    from helljumper.models.efficientstream_mlx import Engine

    mx.set_cache_limit(32 * 1024**2)
    wait_for_memory(int(2.75 * GIB))
    engine = worker.submit(
        Engine, name, path, 8000, load_budget=int(2.75 * GIB)
    ).result()
    command = UserCommand(
        1,
        "观察供应商 B 的报价是否加载完成。加载状态改变时只报告新的状态文字。",
    )
    stop = threading.Event()
    fixture = Path(__file__).resolve().parents[1] / "fixtures/quote/web/index.html"
    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=True, args=["--disable-gpu"])
        try:
            page = browser.new_page(
                viewport={"width": 640, "height": 360}, offline=True
            )
            emit(
                event="start",
                backend=name,
                revision=MANIFEST[name]["revision"],
                browser=browser.version,
                source="local_web_pixels",
                command=command.text,
            )
            require_headroom(reserve=0)

            question = (
                "看当前截图，逐项回答以下三个问题，看不清就说看不清。\n"
                "1. 页面右上角的加载状态原文是什么？\n"
                "2. 供应商 B 这一行的打开按钮是什么颜色？\n"
                "3. 这个按钮现在是否可用？"
            )

            def report(chunk):
                state, raw, metrics = engine.update(chunk, command, stop)
                emit(
                    event="update",
                    state=state,
                    start_ms=chunk.start_ms,
                    end_ms=chunk.end_ms,
                    pts_ms=[f.pts_ms for f in chunk.frames],
                    fixture_response=raw,
                    metrics=metrics,
                )

                last = chunk.frames[-1]
                if last.frame not in (1, 50):
                    return
                before = engine.kv[0].offset
                answer = engine.stream_question(question)
                emit(
                    event="loading_control" if last.frame == 1 else "question",
                    source="stream_cache",
                    question=question,
                    answer=answer,
                    frame_ms=last.pts_ms,
                    kv_before=before,
                    kv_after=engine.kv[0].offset,
                    metal_peak_bytes=mx.get_peak_memory(),
                )

            # Playwright objects stay on the main thread. Inference runs serially.
            page.goto(fixture.as_uri())
            start = time.monotonic()

            def snapshot(i):
                data = page.screenshot(type="png")
                pts = round((time.monotonic() - start) * 1000)
                return Frame(i, pts, Image.open(io.BytesIO(data)).convert("RGB"))

            pending = []
            frames = []
            for i in range(50):
                time.sleep(max(0, start + i / 10 - time.monotonic()))
                frames.append(snapshot(i))
                if len(frames) == 2:
                    chunk = VideoChunk(
                        frames[0].pts_ms,
                        frames[-1].pts_ms + 100,
                        tuple(frames),
                        True,
                    )
                    pending.append(worker.submit(report, chunk))
                    frames = []
                if pending and pending[0].done():
                    pending.pop(0).result()
            for future in pending:
                future.result()
            time.sleep(max(0, start + 5 - time.monotonic()))
            current = snapshot(50)
            worker.submit(
                report,
                VideoChunk(current.pts_ms, current.pts_ms + 1, (current,), False),
            ).result()
        finally:
            browser.close()


if __name__ == "__main__":
    if sys.argv[1:] == ["--worker"]:
        with ThreadPoolExecutor(max_workers=1) as worker:
            observe(worker)
    else:
        wait_for_memory(RESERVE)
        raise SystemExit(guarded(__file__, RESERVE))
