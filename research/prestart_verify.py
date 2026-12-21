"""Compare independent Terra verifiers on the same in-memory TravelHub image."""

import argparse
import asyncio
import hashlib
import io
import json
import time
from contextlib import aclosing
from pathlib import Path

from helljumper.harness.decision import RULES, SCHEMA, Config, Decision, Planner
from helljumper.platforms.macos.capture import capture
from helljumper.platforms.macos.desktop import window_by_id

from .live_unseen import SCOPE
from .live_window import display_for_test
from .terra_prompt_probe import TimedSession

GOALS = (
    (
        "AB",
        "Set the destination to Prague, leave the origin empty, with two adults and one room.",
    ),
    (
        "BA",
        "Set the destination to Riga, leave the origin empty, with two adults and one room.",
    ),
    (
        "BA",
        "Set the origin to Prague, leave the destination empty, with two adults and one room.",
    ),
    (
        "AB",
        "Set the destination to Prague, leave the origin empty, with three adults and one room.",
    ),
)
LEAD = 8


async def run(args, log):
    def record(**row):
        print(json.dumps(row, ensure_ascii=False), file=log, flush=True)

    cfg = Config.read(Path("helljumper.toml"))
    planner = Planner(cfg)
    if not planner.session or cfg.model != "gpt-6.1-terra":
        raise ValueError("Terra stdio required")
    window = window_by_id(args.window)
    display_for_test(window)
    async with aclosing(
        capture(4, args.window, region=args.region, capture_fps=12)
    ) as stream:
        async for frame in stream:
            if frame.discontinuity or window_by_id(args.window) != window:
                raise ValueError("Stream or window changed")
            if frame.pts_ms >= 600:
                break
        else:
            raise RuntimeError("Missing observation")
    buf = io.BytesIO()
    frame.pixels.save(buf, "PNG", compress_level=1)
    png = buf.getvalue()
    record(
        kind="config",
        goals=GOALS,
        lead_s=LEAD,
        window=args.window,
        region=args.region,
        frame=frame.frame,
        pts_ms=frame.pts_ms,
        size=frame.pixels.size,
        image_sha256=hashlib.sha256(png).hexdigest(),
        source_sha256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
    )
    seen = set()
    for index, (order, goal) in enumerate(GOALS):
        context = {
            "goal": goal,
            "constraints": SCOPE,
            "mode": "verify",
            "screen_size": frame.pixels.size,
            "history": [],
        }
        for arm in order:
            session = TimedSession(planner.binary, cfg.model)
            try:
                start = time.monotonic()
                if arm == "B":
                    session.begin = start
                    session.timings = {}
                    async with asyncio.timeout(cfg.timeout_s):
                        await session.prepare(RULES, SCHEMA)
                    record(
                        kind="prepared",
                        trial=index,
                        turns=session.turns,
                        timings_ms=session.timings,
                        elapsed_s=time.monotonic() - start,
                    )
                    await asyncio.sleep(max(0, LEAD - (time.monotonic() - start)))
                session.begin = time.monotonic()
                session.timings = {}
                async with asyncio.timeout(cfg.timeout_s):
                    raw = await session.complete(context, RULES, SCHEMA, png=png)
                end = time.monotonic()
                tr = session.last_call
                if tr["thread_id"] in seen or tr["session_turn"] != 1:
                    raise RuntimeError("Unexpected verifier reuse")
                seen.add(tr["thread_id"])
                record(
                    kind="decision",
                    trial=index,
                    arm=arm,
                    model=tr["reported_model"],
                    reply=json.loads(raw),
                    usage=session.usage,
                    timings_ms=session.timings,
                    request_s=end - session.begin,
                    total_s=end - start,
                )
                print(
                    index,
                    arm,
                    Decision.parse(raw).action,
                    round(end - session.begin, 2),
                    flush=True,
                )
            finally:
                await session.close()


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--window", type=int, required=True)
    p.add_argument("--region", type=int, nargs=4, required=True)
    p.add_argument("--out", type=Path, required=True)
    args = p.parse_args()
    with args.out.open("x") as log:
        asyncio.run(run(args, log))
