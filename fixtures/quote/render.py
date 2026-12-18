"""Materialize a video for the reference reader and independent fixture truth."""

import argparse
import json
from pathlib import Path

import av

from helljumper.streaming.sources import quote_layout, synthetic


def render(path, seed):
    ready, retry, rows = quote_layout(seed)
    path.parent.mkdir(exist_ok=True, parents=True)
    with av.open(str(path), "w") as out:
        video = out.add_stream("mpeg4", rate=30)
        video.codec_context.width, video.codec_context.height = 640, 360
        video.codec_context.bit_rate = 4_000_000
        for frame in synthetic(seed):
            out.mux(video.encode(av.VideoFrame.from_image(frame.pixels)))
        out.mux(video.encode())
    truth = {
        "seed": seed,
        "pts_ms": ready,
        "event": "retry" if retry else "quote_ready",
        "rows": rows,
    }
    path.with_suffix(".truth.jsonl").write_text(json.dumps(truth) + "\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("path", type=Path)
    parser.add_argument("--seed", type=int, default=0)
    args = parser.parse_args()
    render(args.path, args.seed)
