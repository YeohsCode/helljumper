"""Verify the pinned upstream source tree before comparing its reader on a local fixture."""

import argparse
import hashlib
import importlib.util
import json
from pathlib import Path

from helljumper.streaming.scheduler import ChunkScheduler
from helljumper.streaming.sources import replay


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("root", type=Path)
    parser.add_argument("video", type=Path)
    args = parser.parse_args()
    pin = json.loads(Path(__file__).with_name("upstream.json").read_text())
    for filename, digest in pin["sha256"].items():
        if hashlib.sha256((args.root / filename).read_bytes()).hexdigest() != digest:
            raise ValueError(f"Wrong revision: {filename}")
    spec = importlib.util.spec_from_file_location(
        "video_frames", args.root / "efficientstream/qwen35/video_frames.py"
    )
    reader = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(reader)
    for fps in [1, 4, 5, 8, 10]:
        upstream = [
            [round(t * 1000) for t in times]
            for _, _, times in reader.seconds(str(args.video), fps)
        ]
        scheduler = ChunkScheduler(fps, 1000)
        result = [
            c for frame in replay(args.video) for c in scheduler.push(frame)
        ] + scheduler.finish()
        local = [[f.pts_ms for f in c.frames] for c in result]
        print(
            json.dumps(
                {
                    "fps": fps,
                    "commit": pin["commit"],
                    "match": upstream == local,
                    "pts_ms": local,
                }
            )
        )
        if upstream != local:
            raise SystemExit(1)


if __name__ == "__main__":
    main()
