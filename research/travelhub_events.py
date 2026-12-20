"""Paired replay of real TravelHub frames; annotations are scoring-only."""

import argparse
import asyncio
import hashlib
import json
import time
from pathlib import Path

from PIL import Image, ImageChops

from helljumper.contracts import Frame, SessionConfig, UserCommand, VideoChunk
from helljumper.harness.control import visible_change, wait_preview
from helljumper.models.weights import MANIFEST
from helljumper.provenance import execution_manifest
from helljumper.streaming.backend import Backend

DEFAULT = Path("runs/osworld-env-20261218/native-planner-01/score/052/frames")
OBSERVER = "efficientstream-mlx"


def changed(before, after):
    if before.size != after.size:
        return True
    return (
        visible_change(wait_preview(before), wait_preview(after))
        or sum(ImageChops.difference(before, after).convert("L").histogram()[45:])
        > 0.00025 * before.width * before.height
    )


def score(truth, detections, end_ms, horizon=1100, *, sources=None):
    pending = sorted(
        zip(detections, detections if sources is None else sources, strict=True)
    )
    matched, missed = [], []
    for event in truth:
        found = next(
            (
                pair
                for pair in pending
                if event <= pair[1] <= pair[0] <= event + horizon
            ),
            None,
        )
        if found is not None:
            pending.remove(found)
            matched.append(round(found[0] - event, 3))
        else:
            missed.append(event)
    return {
        "targets": len(truth),
        "hits": len(matched),
        "misses": len(truth) - len(matched),
        "missed_pts_ms": missed,
        "extra_wakes": len(pending),
        "delay_ms": matched,
        "stream_end_ms": end_ms,
        "horizon_ms": horizon,
    }


def read_frames(folder):
    rows = []
    for line in (folder / "frames.jsonl").read_text().splitlines():
        row = json.loads(line)
        if row["frame"] != len(rows) + 1 or (rows and row["ms"] <= rows[-1]["ms"]):
            raise ValueError("Discontinuous frame manifest")
        path = (folder / row["path"]).resolve(strict=True)
        if (
            path.parent != folder.resolve()
            or hashlib.sha256(path.read_bytes()).hexdigest() != row["sha256"]
        ):
            raise ValueError("Frame integrity failure")
        rows.append(row)
    return rows


async def replay(args, report):
    rows = read_frames(args.frames)
    labels = json.loads(args.labels.read_text())
    report["manifest_sha256"] = hashlib.sha256(
        (args.frames / "frames.jsonl").read_bytes()
    ).hexdigest()
    if report["manifest_sha256"] != labels["manifest_sha256"]:
        raise ValueError("Labels are for a different stream")
    recording = rows
    rows = rows[: labels["end_frame"]]
    if len(rows) != labels["end_frame"]:
        raise ValueError("Incomplete capture")
    truth = [rows[item["frame"] - 1]["ms"] for item in labels["events"]]
    report["annotations"] = labels
    previous = prior_rgb = None
    wakes, costs, fine, fine_costs = [], [], [], []
    for row in rows:
        with Image.open(args.frames / row["path"]) as image:
            pixels = image.convert("RGB")
        began = time.monotonic_ns()
        preview = wait_preview(pixels)
        if previous is not None and visible_change(previous, preview):
            wakes.append((row["ms"], (time.monotonic_ns() - began) / 1e6))
        costs.append((time.monotonic_ns() - began) / 1e6)
        if prior_rgb is not None:
            began = time.monotonic_ns()
            fired = changed(prior_rgb, pixels)
            fine_costs.append((time.monotonic_ns() - began) / 1e6)
            if fired:
                fine.append((row["ms"], fine_costs[-1]))
        prior_rgb = pixels
        previous = preview
    for name, triggers, timings in (
        ("pixel", wakes, costs),
        ("live_pixel", fine, fine_costs),
    ):
        times = [round(pts + cost, 2) for pts, cost in triggers]
        report[name] = {
            "wakes_ms": times,
            "mean_compute_ms": sum(timings) / len(timings),
            **score(truth, times, rows[-1]["ms"], sources=[pts for pts, _ in triggers]),
        }
    if args.full_stream:
        rows = recording
        report["full_stream_frames"] = len(rows)
    backend = Backend(
        OBSERVER,
        bits=args.bits,
        max_pixels=230400,
        bridge_ms=1500,
        compact=args.compact,
    )
    await backend.start(SessionConfig("travelhub-events", capacity=2))
    try:
        await backend.instruct(
            UserCommand(
                1,
                "Watch the visible interface. Report meaningful changes as they occur. Do not infer unseen actions.",
            )
        )
        origin = time.monotonic_ns()

        async def consume():
            async for event in backend.events():
                record = event.record(include_text=True)
                record["delivered_ms"] = round((time.monotonic_ns() - origin) / 1e6)
                report["updates"].append(record)
                if args.full_stream and event.frame % 60 == 0:
                    print(
                        event.frame,
                        event.event,
                        event.metrics.get("metal_active_bytes"),
                        event.metrics.get("metal_peak_bytes"),
                        flush=True,
                    )

        worker = asyncio.create_task(consume())
        try:
            pair = []
            for index, row in enumerate(rows):
                with Image.open(args.frames / row["path"]) as image:
                    frame = Frame(row["frame"], row["ms"], image.convert("RGB"))
                await asyncio.sleep(
                    max(0, row["ms"] / 1000 - (time.monotonic_ns() - origin) / 1e9)
                )
                pair.append(frame)
                if len(pair) == 2 or index == len(rows) - 1:
                    await backend.append(
                        VideoChunk(
                            pair[0].pts_ms,
                            pair[-1].pts_ms + 1,
                            tuple(pair),
                            len(pair) == 2,
                        )
                    )
                    pair = []
            await backend.drain()
        finally:
            try:
                await backend.close()
            finally:
                await worker
    finally:
        if not backend.closed:
            await backend.close()
    for name, predicate in (
        ("spontaneous", lambda row: row["event"] in ("Observe", "Summary", "Response")),
        ("model_change", lambda row: row["metrics"].get("page_refresh")),
    ):
        signals = [
            row
            for row in report["updates"]
            if row["frame"] <= labels["end_frame"] and predicate(row)
        ]
        scored_end = rows[labels["end_frame"] - 1]["ms"]
        times = [row["delivered_ms"] for row in signals]
        report[name] = {
            "wakes_ms": times,
            **score(
                truth, times, scored_end, sources=[row["pts_ms"] for row in signals]
            ),
            "by_source_frame": score(
                truth, [row["pts_ms"] for row in signals], scored_end
            ),
        }
    report["processed_frames"] = sum(
        len(item["metrics"]["frames"])
        for item in report["updates"]
        if item["event"] != "gap"
    )
    report["status"] = (
        "executed" if report["processed_frames"] == len(rows) else "incomplete"
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--frames", type=Path, default=DEFAULT)
    parser.add_argument(
        "--labels", type=Path, default=Path("research/travelhub_labels.json")
    )
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--bits", type=int, choices=(4, 8, 16), default=4)
    parser.add_argument("--compact", action="store_true")
    parser.add_argument(
        "--full-stream",
        action="store_true",
        help="Continue through the entire recording; score only the annotated prefix",
    )
    args = parser.parse_args()
    args.out.parent.mkdir(parents=True, exist_ok=True)
    with args.out.open("x") as output:
        report = {
            "scope": "paced real capture replay; coarse wake-ups only, no task score",
            "bits": args.bits,
            "compact": args.compact,
            "provenance": execution_manifest(Path.cwd(), MANIFEST[OBSERVER]),
            "updates": [],
        }
        try:
            asyncio.run(replay(args, report))
        except (OSError, RuntimeError, ValueError, ImportError) as error:
            report.update(
                status="unavailable_or_failed", error=f"{type(error).__name__}: {error}"
            )
        json.dump(report, output, ensure_ascii=False, indent=2)
        print(
            {
                key: value
                for key, value in report.items()
                if key not in ("updates", "provenance", "annotations")
            }
        )
    raise SystemExit(0 if report["status"] == "executed" else 2)
