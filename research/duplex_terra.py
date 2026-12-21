"""Check the first plan against the real OpenBMB window stream. Never issue input."""

import asyncio
import hashlib
import json
import time
from pathlib import Path

from helljumper.cli import parser
from helljumper.harness.decision import Config, Planner
from helljumper.harness.plan import plan_state
from helljumper.platforms.macos.desktop import window_by_id
from helljumper.streaming.backend import PROBE_QUESTION
from helljumper.streaming.duplex import observe
from research.live_window import destination_goal, display_for_test


async def check(args, journal):
    window = window_by_id(args.window)
    display = display_for_test(window)
    args.question = PROBE_QUESTION
    start = time.monotonic()
    answer = None

    def emit(row):
        nonlocal answer
        if window_by_id(args.window) != window or display_for_test(window) != display:
            raise RuntimeError("Test window changed")
        if row.get("mode") == "TEXT":
            answer = row.copy()
        info = {
            k: v
            for k, v in row.items()
            if k not in ("response", "text", "generated_ids", "raw")
        }
        for key in ("response", "text", "generated_ids", "raw"):
            if row.get(key):
                info[key + "_sha256"] = hashlib.sha256(
                    str(row[key]).encode()
                ).hexdigest()
        info["wall_s"] = round(time.monotonic() - start, 3)
        print(json.dumps(info), file=journal, flush=True)
        print(
            info["event"],
            info.get("mode"),
            info.get("callback_to_output_ms"),
            row.get("response"),
            row.get("raw"),
            flush=True,
        )

    await observe(args, emit)
    if answer is None or answer["vision_embeddings"] != 0:
        raise RuntimeError("No text-only question on the video session")
    elapsed = answer["callback_to_output_ms"]
    current = bool(
        answer["response"]
        and answer["end_of_turn"]
        and not answer["is_listen"]
        and 0 <= elapsed <= 2500
    )
    state = {
        k: answer[k]
        for k in (
            "frame",
            "pts_ms",
            "generation",
            "commit",
            "is_listen",
            "end_of_turn",
            "callback_to_output_ms",
            "question",
        )
    }
    state["status"] = "available" if current else "unavailable"
    if current:
        state["answer"] = answer["response"]
    planner = Planner(
        Config.read(Path("helljumper.toml"), model="gpt-6.1-terra", mode="stream")
    )
    try:
        goal = destination_goal(args.city)
        sent = time.monotonic()
        steps, raw = await plan_state(
            planner,
            {"platform": "macOS", "goal": goal, "video_state": state, "receipts": []},
            "duplex-window",
        )
        emit(
            {
                "event": "first_plan",
                "source_status": state["status"],
                "source_commit": answer["commit"],
                "transport": planner.session.last_call,
                "usage": planner.usage,
                "kinds": [s.kind for s in steps],
                "latency_ms": (time.monotonic() - sent) * 1000,
                "raw": raw,
                "actions": 0,
            }
        )
    finally:
        await planner.close()


if __name__ == "__main__":
    import argparse

    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--city", required=True)
    p.add_argument("--out", type=Path, required=True)
    opt, rest = p.parse_known_args()
    args = parser().parse_args(["duplex", *rest])
    if args.window is None:
        p.error("Expected a live window")
    args.city = opt.city
    with opt.out.open("x") as journal:
        asyncio.run(check(args, journal))
