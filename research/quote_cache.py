"""Compare identical Chromium video samples with and without page refresh."""

import io
import json
import threading
import time
from hashlib import sha256
from pathlib import Path

from PIL import Image
from playwright.sync_api import sync_playwright

from helljumper.contracts import Frame, UserCommand, VideoChunk
from helljumper.models.efficientstream_mlx import Engine
from helljumper.models.weights import MANIFEST, verify

if __package__:
    from .check_mlx import fingerprint
else:
    from check_mlx import fingerprint


def capture():
    fixture = Path(__file__).resolve().parents[1] / "fixtures/quote/web/index.html"
    video = []
    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=True, args=["--disable-gpu"])
        try:
            page = browser.new_page(
                viewport={"width": 640, "height": 360}, offline=True
            )
            page.goto(fixture.as_uri())
            origin = time.monotonic()
            for i in range(50):
                time.sleep(max(0, origin + i / 10 - time.monotonic()))
                payload = page.screenshot(type="png")
                pts = round((time.monotonic() - origin) * 1000)
                video.append(
                    Frame(i, pts, Image.open(io.BytesIO(payload)).convert("RGB"))
                )
        finally:
            browser.close()
    return video


def signature(engine):
    return (
        engine.pos,
        tuple(engine.turns),
        tuple(k.offset for k in engine.kv),
        fingerprint(engine.kv),
        fingerprint(engine.recurrent),
    )


def compare(video):
    name = "efficientstream-mlx"
    command = UserCommand(
        1, "观察供应商 B 的报价是否加载完成。加载状态改变时只报告新的状态文字。"
    )
    question = "请根据网页当前的画面直接回答：报价单当前是什么加载状态？供应商 B 这一行的打开按钮是否可用？请给出画面中的状态文字和按钮颜色作为依据。看不清就说看不清。"
    engine = Engine(name, verify(name), 8000)
    stop = threading.Event()
    print(
        json.dumps(
            {
                "model": name,
                "revision": MANIFEST[name]["revision"],
                "input_sha256": sha256(
                    b"".join(f.pixels.tobytes() for f in video)
                ).hexdigest(),
                "pts_ms": [f.pts_ms for f in video],
                "command": command.text,
                "question": question,
            },
            ensure_ascii=False,
        ),
        flush=True,
    )
    for refresh in (False, True):
        engine.reset()
        engine.refresh_pages = refresh
        for i in range(0, len(video), 2):
            frames = tuple(video[i : i + 2])
            chunk = VideoChunk(frames[0].pts_ms, frames[-1].pts_ms + 100, frames, True)
            state, raw, m = engine.update(chunk, command, stop)
            row = dict(
                refresh_enabled=refresh,
                frame=frames[-1].frame,
                state=state,
                raw=raw,
                **{
                    key: m[key]
                    for key in (
                        "encoded_frames",
                        "reused_frames",
                        "kv_tokens",
                        "cache_hits",
                        "page_refresh",
                        "page_index",
                    )
                },
            )
            if i in (0, len(video) - 2):
                before = signature(engine)
                row["answer"] = engine.stream_question(question)
                row["source"] = "stream_cache"
                row["stream_unchanged"] = before == signature(engine)
                if not row["stream_unchanged"]:
                    raise RuntimeError("Stream modified by question")
            print(json.dumps(row, ensure_ascii=False), flush=True)


if __name__ == "__main__":
    compare(capture())
