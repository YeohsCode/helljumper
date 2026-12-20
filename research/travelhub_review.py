"""Build a visual review sheet and measured timings, never an automatic task score."""

import argparse
import hashlib
import json
from pathlib import Path

from PIL import Image, ImageDraw


def trial(folder, sheet, row):
    source = folder / "events.jsonl"
    records = list(map(json.loads, source.read_text().splitlines()))
    if records[-1].get("status") != "awaiting_review":
        raise ValueError(f"Incomplete trial: {folder}")
    frames = {r["frame"]: r for r in records if r["kind"] == "frame"}
    indexes = [r for r in records if r["kind"] == "visual_index"]
    evidence = [r for r in records if r["kind"] in ("visual_index", "local_check")]
    reuse = records[0].get("reuse", False)
    plans = [r for r in records if r["kind"] == "plan"]
    observations = [r["output"] for r in records if r["kind"] == "observer"]
    if (
        len(evidence) != 4
        or len(indexes) != (2 if reuse else 4)
        or (
            reuse
            and [r.get("check") for r in evidence] != [None, "focus", None, "retention"]
        )
        or any(r["transport"]["image_inputs"] != 1 for r in indexes)
        or len(plans) != 2
        or any(r["transport"]["image_inputs"] for r in plans)
        or len({r["transport"]["thread_id"] for r in plans}) != 1
    ):
        raise ValueError("Not the two-turn text-only planner protocol")
    for col, index in enumerate(evidence):
        frame = frames[index["frame"]]
        path = folder / frame["path"]
        if (
            frame["receipt"] != col
            or hashlib.sha256(path.read_bytes()).hexdigest() != frame["sha256"]
        ):
            raise ValueError("Frame or receipt mismatch")
        with Image.open(path) as pixels:
            if pixels.size not in ((1265, 712), (1280, 720)):
                raise ValueError("Unreviewed viewport for this crop")
            crop = pixels.crop((5, 264, 620, 565)).resize((398, 194))
        x, y = col * 400, row * 220
        sheet.paste(crop, (x, y + 23))
        ImageDraw.Draw(sheet).text(
            (x + 8, y + 4),
            f"{folder.name}    frame {frame['frame']}    {frame['ms']} ms    {index.get('check', 'vision')}",
            "black",
        )
    return {
        "trial": folder.name,
        "sha256": hashlib.sha256(source.read_bytes()).hexdigest(),
        "arm": records[0]["arm"],
        "reuse": reuse,
        "image_calls": len(indexes),
        "model": records[0]["model"],
        "frames": len(frames),
        "elapsed_s": round((records[-1]["ns"] - frames[1]["ns"]) / 1e9, 3),
        "vision_s": round(sum(r["latency_ms"] for r in indexes) / 1000, 3),
        "plan_s": round(sum(r["latency_ms"] for r in plans) / 1000, 3),
        "tokens": sum(r["usage"]["totalTokens"] for r in indexes + plans),
        "wakes": [r["source"] for r in records if r["kind"] == "wake"],
        "observer_updates": len(observations),
        "silence": sum(r["event"] == "Silence" for r in observations),
        "refreshes": sum(bool(r["metrics"].get("page_refresh")) for r in observations),
        "indexed_frames": [r["frame"] for r in indexes],
        "review_frames": [r["frame"] for r in evidence],
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("folders", nargs="+", type=Path)
    options = parser.parse_args()
    sheet = Image.new("RGB", (1600, len(options.folders) * 220), "white")
    metrics = [trial(folder, sheet, i) for i, folder in enumerate(options.folders)]
    options.out.mkdir(parents=True, exist_ok=False)
    sheet.save(options.out / "review.png")
    (options.out / "metrics.json").write_text(json.dumps(metrics, indent=2) + "\n")
