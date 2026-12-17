"""Revisit paired observation and planning frames locally, preserving their timestamps."""

import argparse
import json
import threading
from pathlib import Path

from PIL import Image

from helljumper.contracts import Frame, UserCommand, VideoChunk
from helljumper.models.weights import verify
from helljumper.streaming.backend import PROBE_QUESTION

QUESTIONS = {
    "description": (
        "Describe the current screen in one short phrase. Include one visible "
        "label if legible. Do not suggest actions or infer success."
    ),
    "blank_option": (
        "Look only at the current content area. What is visible right now? Report the "
        "open menu or focused control, otherwise quote a prominent label. If the "
        "content area is blank, say BLANK. Skip browser and website names."
    ),
    "read_text": PROBE_QUESTION,
}


def replay(engine, folder):
    stop = threading.Event()
    command = UserCommand(1, "Watch the desktop for interface changes.")
    for file in sorted(folder.glob("[0-9][0-9][0-9].json")):
        row = json.loads(file.read_text())
        for index, obs in enumerate(row["observations"]):
            if "image" not in obs:
                continue
            engine.reset()
            pair = [
                (obs, folder / f"{file.stem}-source-{index}.png"),
                (row, file.with_suffix(".png")),
            ]
            for item, image_path in pair:
                ms = item["ms"]
                with Image.open(image_path) as image:
                    frame = Frame(item["frame"], ms, image.convert("RGB"))
                _, _, metrics = engine.update(
                    VideoChunk(ms, ms + 1, (frame,), False), command, stop
                )
                yield {
                    "call": int(file.stem),
                    "source_index": index,
                    "frame": item["frame"],
                    "cache_hits": metrics["cache_hits"],
                    "answers": {
                        name: engine.stream_question(question, limit=28)
                        for name, question in QUESTIONS.items()
                    },
                }


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "folder", type=Path, help="Private per-generation review folder"
    )
    args = parser.parse_args()
    folder = args.folder.resolve(strict=True)
    from helljumper.models.efficientstream_mlx import Engine

    model = "efficientstream-mlx"
    with (folder / "probe-replay.jsonl").open("x") as out:
        for result in replay(
            Engine(model, verify(model), 8000, max_pixels=921600), folder
        ):
            out.write(json.dumps(result, ensure_ascii=False) + "\n")
