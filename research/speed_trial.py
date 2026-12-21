"""Chrome crossover of independent serial planning and task-scoped planning."""

import argparse
import asyncio
import hashlib
import time
from collections import deque
from pathlib import Path

from helljumper.harness import visual_batch as batch
from helljumper.harness.decision import RULES, SCHEMA

from .caret import CaretObserver, changed_after_input
from .live_batch import BatchTrial
from .live_unseen import schedule
from .terra_prompt_probe import UNITS, TimedSession

CASES = Path(__file__).with_name("speed_tasks.json")
REUSE = Path(__file__).with_name("reuse_tasks.json")
PRESTART = Path(__file__).with_name("prestart_tasks.json")


class SpeedTrial(BatchTrial):
    def __init__(self, args):
        super().__init__(args)
        self.limit = 1
        self.caret = CaretObserver()
        self.deltas = deque(maxlen=256)
        self.prestart = args.prestart and args.run.endswith("-B")
        self.started = None
        self.verify_ready = None
        if args.run.endswith("-B") or args.require_timing:
            self.rules = batch.RULES + UNITS
            self.parallel_final = True
        if args.run.endswith("-A") and not args.prestart:
            self.session_key = None
        for planner in (self.detector, self.planner):
            planner.session = TimedSession(planner.binary, self.config.model)

    async def prepare(self, mode, session, rules, schema, key=None):
        session.timings = {}
        session.begin = time.monotonic()
        async with asyncio.timeout(self.config.timeout_s):
            await session.prepare(rules, schema, session_key=key)
        self.record(
            "prepared",
            mode=mode,
            model=session.reported_model,
            turns=session.turns,
            timings_ms=session.timings,
            latency_ms=(time.monotonic() - session.begin) * 1000,
        )

    async def interact(self):
        self.started = time.monotonic()
        self.record("begin", prestart=self.prestart)
        if not self.prestart:
            return await super().interact()
        async with asyncio.TaskGroup() as group:
            self.verify_ready = group.create_task(
                self.prepare("verify", self.planner.session, RULES, SCHEMA)
            )
            await self.prepare(
                "plan",
                self.detector.session,
                self.rules,
                batch.schema(self.limit),
                self.session_key,
            )
            # Pick the latest frame only after the planner is ready.
            return await super().interact()

    async def verify(self):
        if self.verify_ready is not None:
            await self.verify_ready
        return await super().verify()

    def signal(self, kind, frame):
        if (
            self.args.require_timing
            and kind == "efficient"
            and self.anchor
            and frame > self.anchor.frame
            and not self.signals
            and not changed_after_input(
                self.deltas, self.anchor.frame, frame, self.input_start_ns
            )
        ):
            self.record(
                "ignored_refresh",
                id=self.received_id,
                frame=frame,
                anchor=self.anchor.frame,
                input_start_ns=self.input_start_ns,
            )
            return
        super().signal(kind, frame)

    def record(self, kind, **data):
        if kind == "finish" and self.started is not None:
            data["elapsed_wall"] = time.monotonic() - self.started
        if kind == "other_delta":
            self.deltas.append((data["frame"], data["callback_ns"]))
        if kind == "config":
            data.update(
                reuse_only=self.args.cases == REUSE,
                prestart=self.prestart,
                require_delta_for_refresh=self.args.require_timing,
                persistent=bool(self.session_key),
                parallel_final=self.parallel_final,
                rules=self.rules,
                speed_files={
                    p.name: hashlib.sha256(p.read_bytes()).hexdigest()
                    for p in (
                        Path(__file__),
                        Path("research/caret.py"),
                        Path("research/terra_prompt_probe.py"),
                    )
                },
            )
        if kind in ("read", "decision"):
            session = (
                self.detector if data["mode"] == "plan" else self.planner
            ).session
            if kind == "read":
                session.timings = {}
                session.begin = time.monotonic()
            else:
                data["timings_ms"] = session.timings
        super().record(kind, **data)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--window", type=int, required=True)
    p.add_argument("--region", type=int, nargs=4, required=True)
    experiment = p.add_mutually_exclusive_group()
    experiment.add_argument("--reuse-only", action="store_true")
    experiment.add_argument("--prestart", action="store_true")
    p.add_argument("--run", required=True)
    p.add_argument("--out", type=Path, required=True)
    p.set_defaults(cases=CASES, driver="chrome", capacity=12, arm="efficient")
    args = p.parse_args()
    args.require_timing = args.reuse_only or args.prestart
    if args.prestart:
        args.cases = PRESTART
    elif args.reuse_only:
        args.cases = REUSE
    task = schedule(args.cases).get(args.run)
    if task is None:
        p.error("Unknown run for the requested task set")
    args.city, args.goal, args.literal = task["key"], task["goal"], task["text"]
    if args.out.name != args.run or args.literal not in args.goal:
        p.error("Invalid run folder or literal")
    asyncio.run(SpeedTrial(args).run_live())
