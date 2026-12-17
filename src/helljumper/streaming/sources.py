import asyncio
import random
from pathlib import Path

import av
from PIL import Image, ImageDraw, ImageFont

from helljumper.contracts import Frame


def quote_layout(seed):
    rng = random.Random(seed)
    rows = list("ABC")
    rng.shuffle(rows)
    return (
        rng.randint(10, 25) * 100,
        rng.randrange(4) == 0,
        {name: (rng.randint(420, 510), 105 + i * 72) for i, name in enumerate(rows)},
    )


def quote_image(rows, state):
    im = Image.new("RGB", (640, 360), "#edf2fa")
    draw = ImageDraw.Draw(im)
    try:
        font = ImageFont.truetype("/System/Library/Fonts/STHeiti Medium.ttc", 20)
        font.getmask("供")
        zh = True
    except OSError:
        font = (
            ImageFont.truetype("/System/Library/Fonts/Supplemental/Arial.ttf", 20)
            if Path("/System/Library/Fonts/Supplemental/Arial.ttf").exists()
            else ImageFont.load_default(20)
        )
        zh = False

    def label(x, y, en, cn, fill="#192642"):
        draw.text((x, y), cn if zh else en, font=font, fill=fill, anchor="lm")

    label(30, 43, "Quotes  /  RFQ-248", "供应商报价单  /  RFQ-248")
    label(
        458,
        43,
        state.upper(),
        {"loading": "加载中", "ready": "已加载", "retry": "请重试"}[state],
    )
    for name, (x, y) in rows.items():
        draw.rounded_rectangle((24, y - 9, 616, y + 49), radius=9, fill="white")
        label(44, y + 20, "Supplier " + name, "供应商 " + name)
        label(254, y + 20, "RFQ-248-" + name, "RFQ-248-" + name)
        draw.rounded_rectangle(
            (x, y, x + 88, y + 40),
            radius=6,
            fill="#1264db" if state == "ready" else "#a7b0c1",
        )
        label(x + 20, y + 20, "Open", "打开", "white")
    if state == "retry":
        draw.rounded_rectangle((90, 105, 550, 260), radius=10, fill="#7b2422")
        label(160, 180, "Load failed. Retry?", "加载失败，请重试", "white")
    return im


def synthetic(seed=0, duration_ms=5000):
    ready, retry, rows = quote_layout(seed)
    images = {}
    for i in range((duration_ms * 30 + 999) // 1000):
        t = i * 1000 // 30
        state = "loading" if t < ready else ("retry" if retry else "ready")
        if state not in images:
            images[state] = quote_image(rows, state)
        yield Frame(i, t, images[state], min(duration_ms, (i + 1) * 1000 // 30) - t, 42)


def replay(path):
    if not Path(path).is_file():
        raise ValueError(f"No local video: {path}")
    with av.open(str(path), options={"protocol_whitelist": "file"}) as container:
        if not container.streams.video:
            raise ValueError("No video stream")
        video = container.streams.video[0]
        origin = None
        for i, fr in enumerate(container.decode(video)):
            if fr.pts is None:
                raise ValueError(f"Frame {i} has no PTS")
            stamp = fr.pts * fr.time_base
            if origin is None:
                origin = stamp
            t = round((stamp - origin) * 1000)
            span = (
                fr.duration * fr.time_base
                if fr.duration
                else 1 / (video.average_rate or 30)
            )
            yield Frame(i, t, fr.to_image(), round((stamp - origin + span) * 1000) - t)


async def timed(frames, fast=False):
    loop = asyncio.get_running_loop()
    origin = loop.time()
    for frame in frames:
        delay = origin + frame.pts_ms / 1000 - loop.time()
        await asyncio.sleep(0 if fast else max(0, delay))
        yield frame
