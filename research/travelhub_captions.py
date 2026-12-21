"""Offline only. Compare native captions with page refresh and caption prompts varied independently."""

import argparse
import hashlib
import json
import threading
from pathlib import Path

from helljumper.contracts import UserCommand, VideoChunk
from helljumper.models.efficientstream_mlx import Engine
from helljumper.models.weights import MANIFEST, verify
from helljumper.provenance import execution_manifest

from .travelhub_matrix import MODEL, load_case


def run(args, out):
    from streaming_qwen import prompts

    log = args.folder / "events.jsonl"
    records = list(map(json.loads, log.read_text().splitlines()))
    frames = [load_case(args.folder, r) for r in records if r["kind"] == "frame"]
    if records[-1].get("status") != "awaiting_review" or any(
        f.frame != i + 1 for i, f in enumerate(frames)
    ):
        raise ValueError("Incomplete trial")

    def emit(**data):
        print(json.dumps(data, ensure_ascii=False), file=out, flush=True)

    emit(
        log_sha256=hashlib.sha256(log.read_bytes()).hexdigest(),
        prompts_sha256=hashlib.sha256(Path(prompts.__file__).read_bytes()).hexdigest(),
        script_sha256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        provenance=execution_manifest(Path.cwd(), MANIFEST[MODEL]),
    )
    engine = Engine(MODEL, verify(MODEL), 8000, bits=16)
    stop = threading.Event()
    for caption in (False, True):
        for refresh in (True, False):
            engine.reset()
            engine.refresh_pages = refresh
            cmd = UserCommand(
                1, "Observe the visible interface without predicting future actions."
            )
            if caption:
                cmd = UserCommand(
                    1,
                    prompts.CAPTION_INSTRUCTION.replace("<VIDEO_CONTEXT>", "").strip(),
                    stream_system=prompts.CAPTION_SYSTEM,
                )
            for i in range(0, len(frames), 2):
                pair = tuple(frames[i : i + 2])
                event, raw, metrics = engine.update(
                    VideoChunk(
                        pair[0].pts_ms, pair[-1].pts_ms + 1, pair, len(pair) == 2
                    ),
                    cmd,
                    stop,
                )
                emit(
                    caption=caption,
                    refresh=refresh,
                    event=event,
                    raw=raw,
                    frame=pair[-1].frame,
                    ms=pair[-1].pts_ms,
                    metrics=metrics,
                    comparison=engine.last_comparison,
                )
                if event != "Silence":
                    print(caption, refresh, pair[-1].frame, raw, flush=True)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("folder", type=Path)
    p.add_argument("--out", type=Path, required=True)
    args = p.parse_args()
    with args.out.open("x") as output:
        run(args, output)
