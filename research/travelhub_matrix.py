"""Compare precision, resolution and cache history on labelled real frames. No input."""

import argparse
import asyncio
import hashlib
import json
from pathlib import Path

from helljumper.contracts import SessionConfig, UserCommand, VideoChunk
from helljumper.models.weights import MANIFEST
from helljumper.provenance import execution_manifest
from helljumper.streaming.backend import Backend
from helljumper.streaming.state import parse_location

from .travelhub_semantic import QUESTION

MODEL = "efficientstream-mlx"
QUESTIONS = {
    "combined": QUESTION,
    "modal": "Is a website modal dialog dimming and blocking the page? Ignore browser chrome and dropdown menus. Return only YES, NO or UNKNOWN.",
    "text": "Transcribe only the exact text inside the destination input, including its placeholder. Ignore suggestion rows and cards. Return UNKNOWN if unreadable.",
    "value": "Read the editable destination input in the search form. Return only its current typed text, EMPTY for placeholder text, or UNKNOWN if unreadable. Do not use suggestion rows or cards.",
    "location": "Locate this visible clickable target: destination input field. Use the current screen only. Return one complete JSON object with exactly four keys: found (boolean), x (integer), y (integer), evidence (the actual visible label). x and y are the target's center, normalized 0..1000 from the top-left of the full captured window. If absent or ambiguous set found=false and explain in evidence. Include the closing brace. Do not output prose or example coordinates.",
}


def load_case(folder, row):
    from PIL import Image

    from helljumper.contracts import Frame

    path = folder / row["path"]
    if hashlib.sha256(path.read_bytes()).hexdigest() != row["sha256"]:
        raise ValueError(f"Source changed: {path}")
    with Image.open(path) as image:
        return Frame(row["frame"], row["ms"], image.convert("RGB"))


async def run(args, out):
    rows = json.loads(args.labels.read_bytes())
    frames = [load_case(args.frames, row) for row in rows]
    backend = Backend(
        MODEL, bits=args.bits, compact=args.compact, max_pixels=args.pixels
    )

    def emit(**data):
        print(json.dumps(data, ensure_ascii=False), file=out, flush=True)

    emit(
        config=vars(args)
        | {
            "out": str(args.out),
            "frames": str(args.frames),
            "labels": str(args.labels),
        },
        questions=QUESTIONS,
        labels_sha256=hashlib.sha256(args.labels.read_bytes()).hexdigest(),
        script_sha256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        provenance=execution_manifest(Path.cwd(), MANIFEST[MODEL]),
    )
    await backend.start(SessionConfig("travelhub-matrix"))
    events = backend.events()
    try:
        for i, row in enumerate(rows):
            generation = i + 1
            await backend.instruct(
                UserCommand(
                    generation,
                    "Observe the visible interface without predicting future actions.",
                )
            )
            history = []
            for frame in frames[max(0, i + 1 - args.history) : i + 1]:
                await backend.append(
                    VideoChunk(frame.pts_ms, frame.pts_ms + 1, (frame,), True)
                )
                event = await asyncio.wait_for(anext(events), 30)
                if (
                    event.event == "gap"
                    or event.frame != frame.frame
                    or event.generation != generation
                ):
                    raise ValueError("Lost source frame")
                history.append(event.record(include_text=True))
            answers = {}
            expected = row["expected"].copy()
            expected["combined"] = (
                "BLOCKED" if expected["modal"] == "YES" else expected["text"]
            )
            for name, question in QUESTIONS.items():
                if name not in expected and name != "location":
                    continue
                reply = await backend.query(question, frame.frame, timeout=10, limit=96)
                if (
                    reply["generation"] != generation
                    or reply["frame"] != frame.frame
                    or reply["pts_ms"] != frame.pts_ms
                    or reply["additional_vision_calls"]
                    or (answers and reply["commit"] != answers["combined"]["commit"])
                ):
                    raise ValueError("Invalid committed evidence")
                text = reply["text"] if reply["finish_reason"] == "eos" else None
                if name == "location":
                    reply["parsed"] = parse_location(text)
                else:
                    reply["correct"] = text == expected[name]
                answers[name] = reply
            emit(source=row, updates=history, answers=answers)
            print(
                row["path"], {k: v["text"][:45] for k, v in answers.items()}, flush=True
            )
    finally:
        await events.aclose()
        await backend.close()


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument(
        "--frames",
        type=Path,
        default=Path(".local/osworld/terra-minicpm-052-16/planner/review/1"),
    )
    p.add_argument(
        "--labels", type=Path, default=Path(__file__).with_name("travelhub_mac21.json")
    )
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--bits", type=int, choices=[4, 8, 16], default=16)
    p.add_argument("--compact", action="store_true")
    p.add_argument("--pixels", type=int, default=230400)
    p.add_argument("--history", type=int, choices=[1, 2, 4, 8], default=1)
    args = p.parse_args()
    args.out.parent.mkdir(exist_ok=True, parents=True)
    with args.out.open("x") as out:
        asyncio.run(run(args, out))
