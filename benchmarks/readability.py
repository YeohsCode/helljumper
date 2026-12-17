"""Render the quote layout at three screen sizes and measure Chinese status reading."""

import argparse
import json
import re
import threading
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont

from helljumper.contracts import Frame, UserCommand, VideoChunk
from helljumper.models.weights import MANIFEST
from helljumper.streaming.backend import load
from helljumper.streaming.sources import quote_layout

SIZES = ((1920, 1080), (2880, 1800), (3840, 2160))
MODES = {"low": 230400, "high": 921600, "sharpen": 921600}
SYSTEM = (
    "读取报价单画面。逐字抄写页面显示的中文加载状态，再给出指定供应商可用的打开按钮中心。"
    "只输出一行：状态文字|x,y。坐标为 0 到 1000 的整数。按钮尚不可用时坐标写 null。"
)


def render(size, font_px, ready):
    w, h = size
    sx, sy = w / 640, h / 360
    image = Image.new("RGB", size, "#edf2fa")
    draw = ImageDraw.Draw(image)
    font = ImageFont.truetype("/System/Library/Fonts/STHeiti Medium.ttc", font_px)

    def label(x, y, text, color="#192642"):
        draw.text(
            (round(x * sx), round(y * sy)), text, fill=color, font=font, anchor="lm"
        )

    label(30, 43, "供应商报价单  /  RFQ-248")
    label(458, 43, "已加载" if ready else "加载中")
    for supplier, (x, y) in quote_layout(0)[2].items():
        draw.rounded_rectangle(
            (24 * sx, (y - 9) * sy, 616 * sx, (y + 49) * sy),
            radius=9 * sx,
            fill="white",
        )
        label(44, y + 20, "供应商 " + supplier)
        label(254, y + 20, "RFQ-248-" + supplier)
        draw.rounded_rectangle(
            (x * sx, y * sy, (x + 88) * sx, (y + 40) * sy),
            radius=6 * sx,
            fill="#1264db" if ready else "#a7b0c1",
        )
        label(x + 20, y + 20, "打开", "white")
        draw.rectangle(
            (205 * sx, (y + 20) * sy, 205 * sx + font_px, (y + 20) * sy + font_px),
            outline="#45546a",
            width=1,
        )
    return image


def distance(a, b):
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i]
        for j, cb in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[-1] + 1, prev[j - 1] + (ca != cb)))
        prev = cur
    return prev[-1]


def parse(raw):
    label, _, coords = (
        re.sub(r"^</(?:Observe|Response|Summary)>\s*", "", raw).strip().partition("|")
    )
    text = "".join(re.findall("[一-鿿]", label))
    match = re.fullmatch(r"\s*(\d{1,4})[,，]\s*(\d{1,4})\s*", coords)
    point = list(map(int, match.groups())) if match else None
    return text, point if point and max(point) <= 1000 else None


def measure(engine, size, font_px, mode, control):
    engine.reset()
    engine.max_pixels = MODES[mode]
    replies = []
    instruction = SYSTEM
    if control == "checkbox":
        instruction = SYSTEM.replace(
            "可用的打开按钮中心", "同行的小复选框中心"
        ).replace("按钮尚不可用时", "页面尚在加载时")
    cmd = UserCommand(1, "目标是供应商 B。", stream_system=instruction)
    for i in range(2):
        img = render(size, font_px, i)
        if mode == "sharpen":
            img = img.filter(
                ImageFilter.UnsharpMask(radius=1.5, percent=175, threshold=3)
            )
        pair = tuple(Frame(2 * i + j, i * 200 + 100 * j, img, 100) for j in range(2))
        _, raw, metrics = engine.update(
            VideoChunk(200 * i, 200 * i + 200, pair, True), cmd, threading.Event()
        )
        replies.append(raw)
    first, early = parse(replies[0])
    last, point = parse(replies[1])
    x, y = quote_layout(0)[2]["B"]
    if control == "checkbox":
        left, top = 205 * size[0] / 640, (y + 20) * size[1] / 360
        right, bottom = left + font_px, top + font_px
    else:
        left, top = x * size[0] / 640, y * size[1] / 360
        right, bottom = (x + 88) * size[0] / 640, (y + 40) * size[1] / 360
    return {
        "control": control,
        "point": point,
        "target_px": [left, top, right, bottom],
        "size": size,
        "font_px": font_px,
        "mode": mode,
        "encoded_size": metrics["encoded_size"],
        "raw": replies,
        "status_cer": (distance(first, "加载中") + distance(last, "已加载")) / 6,
        "transition": first == "加载中" and last == "已加载",
        "early": early is not None,
        "hit": point is not None
        and left <= point[0] * size[0] / 1000 <= right
        and top <= point[1] * size[1] / 1000 <= bottom,
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    engine = load("efficientstream-mlx", 8000)
    args.output.parent.mkdir(exist_ok=True, parents=True)
    with args.output.open("x") as out:
        for size in SIZES:
            for font in (12, 16, 20):
                for mode in MODES:
                    for control in ("button", "checkbox"):
                        record = measure(engine, size, font, mode, control)
                        record["revision"] = MANIFEST["efficientstream-mlx"]["revision"]
                        print(
                            json.dumps(record, ensure_ascii=False), file=out, flush=True
                        )


if __name__ == "__main__":
    main()
