"""Replay real indexed frames and challenge tracking with other real interaction phases."""

import argparse
import hashlib
import json
from pathlib import Path

from PIL import Image

from helljumper.contracts import Frame

from .travelhub_grounding import decode_point
from .travelhub_reuse import FieldTrack


def rejected(check, frame):
    try:
        check(frame)
    except ValueError:
        return True
    raise ValueError(f"Unexpectedly accepted frame {frame.frame} for {check.__name__}")


def replay(folder):
    records = list(map(json.loads, (folder / "events.jsonl").read_text().splitlines()))
    frames = [r for r in records if r["kind"] == "frame"]
    indexes = [r for r in records if r["kind"] == "visual_index"]
    if records[-1].get("status") != "awaiting_review" or len(indexes) not in (2, 4):
        raise ValueError("Incomplete recording")

    def load(row):
        path = folder / row["path"]
        if hashlib.sha256(path.read_bytes()).hexdigest() != row["sha256"]:
            raise ValueError("Frame integrity failure")
        with Image.open(path) as image:
            return Frame(row["frame"], row["ms"], image.convert("RGB"))

    home = load(frames[indexes[0]["frame"] - 1])
    typed_index = indexes[1 if len(indexes) == 2 else 2]
    typed = load(frames[typed_index["frame"] - 1])
    detected = json.loads(typed_index["raw"])
    if detected["value"] != records[0]["city"] or len(detected["options"]) != 1:
        raise ValueError("Expected a real, unique detection")

    def point(item):
        return decode_point(json.dumps(item), home.pixels.size)

    focus = [load(r) for r in frames if r["receipt"] == 1]
    track = FieldTrack(
        home.pixels,
        focus[-1].pixels,
        point(json.loads(indexes[0]["raw"])["destination"]),
    )
    for frame in focus:
        track.focus(frame)
    if not track.on or not track.off:
        raise ValueError("No caret transition")
    rejected(track.focus, home)
    rejected(track.focus, typed)
    track.bind_value(
        typed, point(detected["destination"]), point(detected["options"][0])
    )
    for row in frames:
        if row["receipt"] == 2 and row["frame"] > typed.frame:
            track.retain(load(row))
    if track.clear_frame is None:
        raise ValueError("No caret-free reference")
    rejected(track.retain, focus[-1])
    rejected(track.closed, home)
    rejected(track.closed, typed)
    final = [r for r in frames if r["receipt"] == 3]
    if len(final) < 2:
        raise ValueError("Missing subsequent frames")
    for row in final[-2:]:
        track.closed(load(row))
    print(
        folder.name, "retained pixels on two frames; rejected five wrong-phase checks"
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folders", type=Path, nargs="+")
    for folder in parser.parse_args().folders:
        replay(folder)
