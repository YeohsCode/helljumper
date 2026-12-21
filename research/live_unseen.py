"""Run frozen, cross-over TravelHub trials without a destination-specific controller."""

import argparse
import asyncio
import hashlib
import io
import json
import time
from pathlib import Path

from helljumper.harness.decision import RULES, SCHEMA, Decision

from .live_pair import LiveTrial
from .travelhub_events import changed

CASES = Path(__file__).with_suffix(".json")
SCOPE = (
    "Stay on this page. Do not submit, search, apply, sign in or book. "
    "Only CLICK, SCROLL, TYPE, WAIT or DONE. Type only text explicitly requested in the goal."
)


def schedule(cases=CASES):
    runs = {}
    for task in json.loads(cases.read_text()):
        for arm in task["order"]:
            runs[f"{len(runs) + 1:02d}-{arm}"] = task
    return runs


class Unseen(LiveTrial):
    def record(self, kind, **data):
        if kind == "config":
            data["task"] = data.pop("city")
            data["run"] = self.args.run
            data["driver"] = self.args.driver
            data["timer_ms"] = (
                1000
                if self.arm == "timer" or getattr(self, "timer_enabled", False)
                else None
            )
            data["capacity"] = self.args.capacity
            files = [
                self.args.cases,
                Path(__file__),
                Path(__file__).with_name("live_" + self.args.driver + ".js"),
                Path("src/helljumper/platforms/macos/capture.py"),
                Path(__file__).with_name("live_pair.py"),
                Path("src/helljumper/harness/decision.py"),
                Path("research/travelhub_events.py"),
            ]
            data["sha256"] = {
                p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in files
            }
        super().record(kind, **data)

    async def ask(self, frame, mode, history):
        if time.monotonic_ns() - frame.callback_ns > 1_500_000_000:
            raise ValueError("Stream frame too old for decision")
        self.record(
            "read",
            mode=mode,
            frame=frame.frame,
            pts_ms=frame.pts_ms,
            inputs=self.received_id,
        )
        buf = io.BytesIO()
        frame.pixels.save(buf, format="PNG", compress_level=1)
        context = {
            "goal": self.args.goal,
            "constraints": SCOPE,
            "mode": mode,
            "screen_size": frame.pixels.size,
            "history": history,
        }
        session = (self.planner if mode == "verify" else self.detector).session
        began = time.monotonic_ns()
        async with asyncio.timeout(self.config.timeout_s):
            raw = await session.complete(context, RULES, SCHEMA, png=buf.getvalue())
        self.revision += 1
        self.record(
            "decision",
            mode=mode,
            frame=frame.frame,
            pts_ms=frame.pts_ms,
            generation=1,
            commit=self.revision,
            raw=raw,
            reply=json.loads(raw),
            usage=session.usage,
            transport=session.last_call,
            latency_ms=(time.monotonic_ns() - began) / 1e6,
        )
        return Decision.parse(raw)

    async def interact(self):
        await self.wait_for(lambda: self.latest and self.latest.pts_ms >= 600)
        history = []
        while self.calls < 7:
            frame = self.latest
            self.stage = "plan"
            d = await self.ask(frame, "plan", history)
            if d.action == "WAIT":
                await self.wait_for(
                    lambda frame=frame: self.latest.pts_ms >= frame.pts_ms + 1000
                )
                continue
            if not d.evidence.strip():
                raise ValueError("Missing visual evidence")
            if d.action == "DONE":
                if not history or changed(frame.pixels, self.latest.pixels):
                    raise ValueError("No action or unstable final scene")
                self.stage = "verify"
                await self.wait_for(lambda frame=frame: self.latest.frame > frame.frame)
                check = self.latest
                v = await self.ask(check, "verify", [])
                if (
                    v.action != "DONE"
                    or not v.evidence.strip()
                    or changed(check.pixels, self.latest.pixels)
                    or time.monotonic_ns() - self.latest.callback_ns > 1_500_000_000
                ):
                    raise ValueError("Final state unconfirmed")
                return
            if (
                len(history) >= 4
                or self.calls >= 6
                or not (
                    d.action == "CLICK"
                    or (d.action == "SCROLL" and d.args in ("UP", "DOWN"))
                    or (
                        d.action == "TYPE"
                        and history
                        and history[-1]["action"] == "CLICK"
                        and d.args.isascii()
                        and d.args.isalnum()
                        and d.args in self.args.goal
                    )
                )
            ):
                raise ValueError("Outside input scope or budget")
            await self.dispatch(d, frame)
            history.append({"action": d.action, "args": d.args, "status": "posted"})
        raise ValueError("Decision budget exhausted")


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--cases", type=Path, default=CASES)
    p.add_argument("--driver", choices=("unseen", "chrome"), default="unseen")
    p.add_argument("--capacity", type=int, choices=(3, 12), default=3)
    p.add_argument("--run", required=True)
    p.add_argument("--region", type=int, nargs=4, required=True)
    p.add_argument("--window", type=int, required=True)
    p.add_argument("--out", type=Path, required=True)
    args = p.parse_args()
    runs = schedule(args.cases)
    if args.run not in runs:
        p.error("Run not listed in selected case set")
    args.arm = {"A": "pixel", "B": "efficient", "C": "duplex", "T": "timer"}[
        args.run[-1]
    ]
    args.city = runs[args.run]["key"]
    args.goal = runs[args.run]["goal"]
    if args.out.name != args.run:
        p.error("Output directory name must match run ID")
    asyncio.run(Unseen(args).run_live())
