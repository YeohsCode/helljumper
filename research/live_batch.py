"""Live S/M comparison with a persistent planner and stream-checked continuations."""

import argparse
import asyncio
import hashlib
import io
import json
import re
import time
from pathlib import Path

from helljumper.harness import visual_batch as batch
from helljumper.harness.control import consistent

from .live_unseen import Unseen, schedule
from .travelhub_events import changed

CASES = Path(__file__).with_name("batch_tasks.json")


class BatchTrial(Unseen):
    timer_enabled = True
    parallel_final = False
    rules = batch.RULES

    def __init__(self, args):
        super().__init__(args)
        self.limit = 1 if args.run.endswith("-S") else 2
        self.session_key = "visual-batch:" + args.run
        self.broken = False

    def record(self, kind, **data):
        if kind == "config":
            data.update(
                max_steps=self.limit,
                batch_files={
                    p.name: hashlib.sha256(p.read_bytes()).hexdigest()
                    for p in [
                        Path(__file__),
                        Path(batch.__file__),
                        Path("src/helljumper/harness/codex_stdio.py"),
                        Path("src/helljumper/harness/control.py"),
                        Path("src/helljumper/streaming/backend.py"),
                    ]
                },
            )
        if kind == "discontinuity" or (
            kind == "update"
            and (data.get("gap") or data.get("reset") not in (None, "new_task"))
        ):
            self.broken = True
        super().record(kind, **data)

    def check_stream(self):
        if (
            self.broken
            or (self.arm == "efficient" and self.model.fault)
            or self.stop_requested.is_set()
        ):
            raise RuntimeError("Stream interrupted")
        if time.monotonic_ns() - self.latest.callback_ns > 1_500_000_000:
            raise RuntimeError("Stale stream")

    async def plan(self, frame, history, previous, rejection):
        self.check_stream()
        self.record(
            "read",
            mode="plan",
            frame=frame.frame,
            pts_ms=frame.pts_ms,
            inputs=self.received_id,
        )
        buf = io.BytesIO()
        frame.pixels.save(buf, format="PNG", compress_level=1)
        session = self.detector.session
        context = {
            "goal": self.args.goal,
            "max_steps": self.limit,
            "screen_size": frame.pixels.size,
            "frame": frame.frame,
            "history": history,
        }
        if rejection:
            context["rejection"] = (
                "Nothing from the rejected plan was executed. A click point fell outside "
                "its target box. Re-evaluate the current image. Return both point and box "
                "in normalized coordinates, x=1000 at right and y=1000 at bottom."
            )
        began = time.monotonic_ns()
        async with asyncio.timeout(self.config.timeout_s):
            raw = await session.complete(
                context,
                self.rules,
                batch.schema(self.limit),
                png=buf.getvalue(),
                session_key=self.session_key,
            )
        self.revision += 1
        self.record(
            "decision",
            mode="plan",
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
        self.check_stream()
        return batch.parse(raw, self.limit, self.args.literal, previous)

    async def query_pair(self, questions, minimum):
        try:
            async with asyncio.TaskGroup() as group:
                jobs = [
                    group.create_task(
                        self.model.query(q, minimum_frame=minimum, timeout=3, limit=12)
                    )
                    for q in questions
                ]
        except ExceptionGroup as exc:
            if exc.split(TimeoutError)[1]:
                raise
            raise TimeoutError from exc
        return [job.result() for job in jobs]

    async def check_effect(self, action, after):
        contrary = {
            "FOCUS": f"{action.target} does not have input focus.",
            "SELECT": f"{action.target} is not selected or checked.",
            "OPEN": f"{action.target} is still closed.",
            "ENTER": f"{action.target} is empty.",
        }[action.effect]
        questions = [
            "Inspect only the latest visible screen. Is this condition visibly true now "
            f"for {action.target}? {claim} "
            "Answer only YES if directly visible, NO if contradicted, UNKNOWN otherwise."
            for claim in (action.expect, contrary)
        ]
        try:
            answers = await self.query_pair(questions, after.frame)
        except TimeoutError:
            self.record(
                "effect", id=self.received_id, minimum=after.frame, status="timeout"
            )
            return False
        now = time.monotonic_ns()
        same = all(
            answers[0][k] == answers[1][k]
            for k in ("frame", "commit", "page", "generation")
        )
        valid = (
            same
            and not changed(after.pixels, self.latest.pixels)
            and all(
                a["generation"] == 1
                and a["commit"] > 0
                and a["frame"] >= after.frame
                and a["window"] == after.window
                and 0 <= (now - a["callback_ns"]) / 1e6 <= 2500
                and not a["additional_vision_calls"]
                and a["finish_reason"] == "eos"
                for a in answers
            )
        )
        yes = valid and all(
            re.fullmatch(expected + r"[.!]?", a["text"].strip(), re.IGNORECASE)
            for expected, a in zip(("yes", "no"), answers, strict=True)
        )
        self.record(
            "effect",
            id=self.received_id,
            minimum=after.frame,
            questions=questions,
            answers=answers,
            valid=valid,
            same_commit=same,
            status="yes" if yes else "unconfirmed",
        )
        return yes

    async def verify(self):
        self.stage = "verify"
        prev = self.latest.frame
        await self.wait_for(lambda: self.latest.frame > prev)
        self.check_stream()
        frame = self.latest
        v = await self.ask(frame, "verify", [])
        self.check_stream()
        if (
            v.action != "DONE"
            or not v.evidence.strip()
            or changed(frame.pixels, self.latest.pixels)
        ):
            raise ValueError("Independent final check failed")
        return frame

    async def interact(self):
        await self.wait_for(lambda: self.latest and self.latest.pts_ms >= 600)
        history = []
        previous = None
        rejection = False
        retried = False
        while self.calls < 6:
            self.stage = "plan"
            frame = self.latest
            try:
                steps, final = await self.plan(frame, history, previous, rejection)
            except batch.OutsideTarget:
                self.record("reject", plan=self.revision, reason="outside_box")
                if retried:
                    raise
                retried = rejection = True
                await self.wait_for(lambda frame=frame: self.latest.frame > frame.frame)
                continue
            rejection = False
            if not steps:
                if final and history:
                    return await self.verify()
                raise ValueError("Planner cannot continue")
            if len(steps) + len(history) > 4:
                raise ValueError("Input budget exhausted")
            plan_id = self.revision
            source = frame
            for index, step in enumerate(steps):
                self.check_stream()
                if step.action == "TYPE" and any(
                    h["action"] == "TYPE" for h in history
                ):
                    raise ValueError("Repeated typing blocked")
                if (
                    index
                    and step.action == "CLICK"
                    and not consistent(
                        frame.pixels, self.latest.pixels, step.decision()
                    )
                ):
                    self.record("discard", plan=plan_id, reason="stale_target")
                    break
                self.record(
                    "step",
                    plan=plan_id,
                    index=index,
                    frame=source.frame,
                    planned_on=frame.frame,
                    remaining=len(steps) - index - 1,
                )
                after = await self.dispatch(step.decision(), source)
                previous = step
                if self.parallel_final and final and index == len(steps) - 1:
                    # Both checks see post-receipt video. Only the independent
                    # verifier can confirm success. No more actions are dispatched.
                    self.record(
                        "parallel_final", id=self.received_id, minimum=after.frame
                    )
                    async with asyncio.TaskGroup() as group:
                        group.create_task(self.check_effect(step, after))
                        verdict = group.create_task(self.verify())
                    self.check_stream()
                    # A slow local observation can outlast the verifier.
                    if changed(verdict.result().pixels, self.latest.pixels):
                        raise ValueError("Scene changed during final checks")
                    return
                ok = await self.check_effect(step, after)
                self.check_stream()
                history.append(
                    {
                        "action": step.action,
                        "args": step.args,
                        "target": step.target,
                        "status": "posted",
                        "local_check": "yes" if ok else "unconfirmed",
                    }
                )
                if index + 1 < len(steps):
                    following = steps[index + 1]
                    veto = batch.local_change(
                        self.anchor.pixels, self.latest.pixels, step, following
                    )
                    if not ok or veto:
                        self.record(
                            "discard", plan=plan_id, reason=veto or "local_unconfirmed"
                        )
                        break
                    source = self.latest
            else:
                if final:
                    return await self.verify()
        raise ValueError("Plan budget exhausted")


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--window", type=int, required=True)
    p.add_argument("--region", type=int, nargs=4, required=True)
    p.add_argument("--run", choices=list(schedule(CASES)), required=True)
    p.add_argument("--out", type=Path, required=True)
    p.set_defaults(cases=CASES, driver="chrome", capacity=3, arm="efficient")
    args = p.parse_args()
    task = schedule(CASES)[args.run]
    args.city, args.goal, args.literal = task["key"], task["goal"], task["text"]
    if args.out.name != args.run or args.literal not in args.goal:
        p.error("Invalid run folder or literal")
    asyncio.run(BatchTrial(args).run_live())
