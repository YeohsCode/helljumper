"""Run the real controls on a live viewport. Relay proposals via the built-in browser.

A line containing 'posted' acknowledges actual dispatch only. The next video
state must still establish the result. No image files or browser APIs here.
"""

import argparse
import asyncio
import hashlib
import io
import json
import sys
import time
from contextlib import aclosing
from pathlib import Path

from helljumper.contracts import SessionConfig, UserCommand
from helljumper.harness.control import Control, Snapshot
from helljumper.harness.decision import Config, Planner
from helljumper.harness.stream_control import StreamControl
from helljumper.models.weights import DEFAULT_OBSERVER, MANIFEST
from helljumper.platforms.macos.capture import capture
from helljumper.platforms.macos.desktop import window_by_id
from helljumper.streaming.backend import Backend
from helljumper.streaming.live import live_samples
from helljumper.streaming.scheduler import ChunkScheduler
from research.live_window import destination_goal, display_for_test


async def run(args, journal):
    window = window_by_id(args.window)
    display = display_for_test(window)
    local = args.arm == "stream"
    config = Config.read(
        Path("helljumper.toml"), model="gpt-6.1-terra", mode=args.arm, max_calls=6
    )
    planner = Planner(config)
    if not planner.session:
        raise RuntimeError("Requires Codex stdio")
    start = time.monotonic()
    ack, status = 0, ""
    done = asyncio.Event()
    counts = {
        "delivered": 0,
        "sampled": 0,
        "submitted": 0,
        "committed": 0,
        "dropped": 0,
    }

    def record(row):
        safe = {
            k: v
            for k, v in row.items()
            if k
            in {
                "event",
                "transport",
                "usage",
                "commit",
                "generation",
                "page",
                "frame",
                "pts_ms",
                "status",
                "confirmed",
                "posted",
                "kind",
                "action",
                "call",
                "latency_ms",
                "callback_to_answer_ms",
                "additional_vision_calls",
                "window",
                "region",
                "arm",
                "revision",
                "counts",
                "mode",
                "display",
                "input_posted",
                "age_ms",
                "changed_during_call",
                "display_id",
                "size",
                "callback_to_commit_ms",
            }
        }
        if row["event"] == "decision":
            safe["transport"] = dict(planner.session.last_call)
        for key in ["answer", "raw", "evidence"]:
            if row.get(key):
                safe[key + "_sha256"] = hashlib.sha256(
                    str(row[key]).encode()
                ).hexdigest()
        if row.get("steps"):
            safe["kinds"] = [s["kind"] for s in row["steps"]]
        safe["elapsed_s"] = round(time.monotonic() - start, 3)
        if row["event"] != "update":
            print(
                safe["elapsed_s"],
                row["event"],
                row.get(
                    "answer",
                    row.get(
                        "steps",
                        row.get("reason", row.get("action", row.get("status", ""))),
                    ),
                ),
                flush=True,
            )
        print(json.dumps(safe), file=journal, flush=True)

    record(
        {
            "event": "start",
            "arm": args.arm,
            "window": args.window,
            "region": args.region,
            "display_id": display,
            "revision": MANIFEST[DEFAULT_OBSERVER]["revision"] if local else None,
        }
    )
    goal = destination_goal(args.city)
    backend = (
        Backend(DEFAULT_OBSERVER, bits=4, compact=True, bridge_ms=1500)
        if local
        else None
    )
    if backend:
        await backend.start(SessionConfig("live-travelhub", capacity=2))
        await backend.instruct(
            UserCommand(
                1,
                "Observe the visible interface and its changes. Read actual input values, open menus and modal text. Never infer values from a requested destination or task goal.",
            )
        )
        control = StreamControl(planner, goal, record, backend)
    else:
        control = Control(planner, goal, record)

    async def frames():
        source = capture(4, args.window, region=args.region)
        schedule = ChunkScheduler(4, 500)
        async with aclosing(live_samples(source, lambda: schedule)) as samples:
            async for frame, selected, chunks in samples:
                counts["delivered"] += int(frame is not None)
                if selected:
                    if (
                        window_by_id(args.window) != window
                        or display_for_test(window) != display
                    ):
                        raise RuntimeError("Window moved")
                    counts["sampled"] += 1
                    payload = b""
                    if not local:
                        buf = io.BytesIO()
                        frame.pixels.save(buf, format="PNG", compress_level=1)
                        payload = buf.getvalue()
                    control.update(
                        Snapshot(
                            frame.frame,
                            frame.pts_ms,
                            frame.pixels,
                            payload,
                            ack,
                            status,
                        )
                    )
                if backend:
                    for chunk in chunks:
                        await backend.append(chunk)
                        counts["submitted"] += len(chunk.frames)

    async def events():
        async for e in backend.events():
            control.observe(e)
            counts["committed"] += len(e.metrics.get("frames", []))
            counts["dropped"] += e.metrics.get("dropped", 0)
            record(
                {
                    "event": "update",
                    "generation": e.generation,
                    "frame": e.frame,
                    "pts_ms": e.pts_ms,
                    "commit": e.metrics.get("commit"),
                    "callback_to_commit_ms": e.metrics.get("callback_to_commit_ms"),
                }
            )

    async def send(current, command):
        nonlocal ack, status
        if command in (None, "DONE", "UNAVAILABLE"):
            record(
                {
                    "event": "stop",
                    "status": command or "budget",
                    "frame": current.number,
                }
            )
            done.set()
            return "stopped"
        if command == "WAIT":
            status = "wait"
        else:
            if not (command.startswith("CLICK ") or command == f"TYPE {args.city}"):
                record({"event": "outside_scope"})
                done.set()
                return "blocked"
            print("BROWSER", command, flush=True)
            loop = asyncio.get_running_loop()
            received = loop.create_future()
            loop.add_reader(
                sys.stdin,
                lambda: (
                    not received.done()
                    and received.set_result(sys.stdin.readline().strip())
                ),
            )
            try:
                reply = await received
            finally:
                loop.remove_reader(sys.stdin)
            if reply != "posted":
                done.set()
                return "not_posted"
            status = "input_posted"
            record(
                {
                    "event": "receipt",
                    "action": command.split()[0],
                    "frame": current.number,
                    "posted": True,
                }
            )
        ack = current.number
        return status

    try:
        async with asyncio.TaskGroup() as group:
            tasks = [group.create_task(frames()), group.create_task(control.run(send))]
            if backend:
                tasks.append(group.create_task(events()))
            try:
                await asyncio.wait_for(done.wait(), 120)
            finally:
                for t in tasks:
                    t.cancel()
    finally:
        await planner.close()
        if backend:
            await backend.cancel(1)
            await backend.close()
        record({"event": "end", "counts": counts})


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--window", type=int, required=True)
    parser.add_argument("--region", type=int, nargs=4, required=True)
    parser.add_argument("--arm", choices=("planner", "stream"), required=True)
    parser.add_argument("--city", required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    with args.out.open("x") as journal:
        asyncio.run(run(args, journal))
