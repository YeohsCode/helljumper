"""Continuous video state -> persistent text plans -> guarded real input.

No screenshot is sent to the planner. All visual queries use committed cache.
"""

import time
from dataclasses import asdict

from ..streaming.backend import PROBE_QUESTION
from ..streaming.state import VideoState
from .control import consistent
from .decision import Decision
from .plan import plan_state

INPUT_KINDS = {"CLICK", "TYPE", "PRESS", "HOTKEY", "SCROLL"}


def completion_allowed(receipts):
    """Receipt invariant, not a judgment that the user's goal was achieved."""
    inputs = [r for r in receipts if r.get("kind") in INPUT_KINDS]
    return (
        bool(inputs)
        and all(
            r.get("status") == "model_confirmed" and r.get("posted") is True
            for r in inputs
            if r.get("posted") is True
        )
        and any(r.get("posted") is True for r in inputs)
        and inputs[-1].get("status") == "model_confirmed"
    )


class StreamControl:
    def __init__(
        self, planner, goal, record, observer, *, start_only=False, review=None
    ):
        if observer is None or observer.name != "efficientstream-mlx":
            raise ValueError("Stream control requires the real EfficientStream cache")
        if planner.session is None:
            raise ValueError("Stream control requires persistent Codex stdio planning")
        self.planner, self.goal, self.record = planner, goal, record
        self.config, self.observer = planner.config, observer
        self.state = VideoState(observer, record, judge=self.verify_condition)
        self.calls = 0
        self.grounding_failures = 0
        self.history = []
        self.start_only = start_only
        self.review = review
        self.key = f"stream:{observer.config.session}:{observer.command.generation}"

    async def verify_condition(self, condition, evidence):
        if self.calls >= self.config.max_calls:
            return False
        self.calls += 1
        began = time.monotonic_ns()
        steps, raw = await plan_state(
            self.planner,
            {
                "request_type": "verify_condition",
                "condition": condition,
                "video_state": evidence.record(),
            },
            self.key,
        )
        confirmed = steps[0].kind == "CONFIRMED"
        self.record(
            {
                "event": "condition_judgment",
                "call": self.calls,
                "condition": condition,
                "evidence_frame": evidence.frame,
                "confirmed": confirmed,
                "raw": raw,
                "transport": self.planner.session.last_call,
                "usage": self.planner.usage,
                "latency_ms": (time.monotonic_ns() - began) / 1e6,
            }
        )
        return confirmed

    def review_frame(self, label, snapshot):
        if self.review and snapshot:
            (
                self.review.folder / f"{self.calls:03}-{label}-{snapshot.number}.png"
            ).write_bytes(snapshot.png)

    def update(self, snapshot):
        self.state.update(snapshot)

    def observe(self, event):
        # Native update events are recorded by assist. Questions read the actual
        # committed cache, rather than substituting event captions for its state.
        if event.metrics.get("reset"):
            self.record(
                {
                    "event": "stream_reset",
                    "frame": event.frame,
                    "reason": event.metrics["reset"],
                }
            )

    async def _new_capture(self, after):
        while self.state.latest is None or self.state.latest.number <= after:
            self.state.changed.clear()
            await self.state.changed.wait()
        return self.state.latest

    async def run(self, send):
        await self._new_capture(-1)
        failures = 0
        while self.calls < self.config.max_calls:
            state = await self.state.query(PROBE_QUESTION, timeout=4)
            if state.status != "available":
                failures += 1
                if failures >= 3:
                    self.record({"event": "stream_unavailable", "reason": state.reason})
                    await send(self.state.latest, "UNAVAILABLE")
                    return
                await self._new_capture(self.state.latest.number)
                continue
            failures = 0
            context = {
                "goal": self.goal,
                "platform": "macOS",
                "video_state": state.record(),
                "receipts": self.history[-8:],
                "screen_size": list(self.state.latest.pixels.size),
            }
            if self.calls:
                # Goal/rules persist in the task thread; only new state and
                # receipts are resent. Prior screen evidence remains historical.
                context.pop("goal")
            self.calls += 1
            began = time.monotonic_ns()
            steps, raw = await plan_state(self.planner, context, self.key)
            self.record(
                {
                    "event": "state_plan",
                    "call": self.calls,
                    "frame": state.frame,
                    "request_ns": began,
                    "reply_ns": time.monotonic_ns(),
                    "latency_ms": (time.monotonic_ns() - began) / 1e6,
                    "transport": self.planner.session.last_call,
                    "usage": self.planner.usage,
                    "steps": [asdict(step) for step in steps],
                    "raw": raw,
                }
            )
            if self.start_only:
                await send(self.state.latest, "STARTED")
                return
            self.review_frame("plan", self.state.latest)
            for index, step in enumerate(steps):
                self.review_frame(f"{index}-before", self.state.latest)
                if step.kind == "STOP":
                    self.record(
                        {
                            "event": "task_stopped",
                            "reason": step.text,
                            "completed": False,
                        }
                    )
                    await send(self.state.latest, "UNAVAILABLE")
                    return
                if step.kind == "LOOK":
                    reply = await self.state.query(step.text)
                    self.history.append({"kind": "LOOK", "result": reply.record()})
                    break
                if step.kind in ("WAIT", "DONE"):
                    if step.kind == "DONE" and not completion_allowed(self.history):
                        self.record(
                            {
                                "event": "completion_rejected",
                                "reason": "no_confirmed_input_or_unresolved_failure",
                            }
                        )
                        self.history.append(
                            {
                                "kind": "DONE",
                                "status": "rejected",
                                "reason": "no_confirmed_input_or_unresolved_failure",
                            }
                        )
                        break
                    reply = await self.state.wait(
                        step.expect, minimum_frame=self.state.latest.number
                    )
                    self.history.append(
                        {
                            "kind": step.kind,
                            "status": "model_confirmed" if reply else "unavailable",
                        }
                    )
                    if step.kind == "DONE" and reply:
                        second = await self.state.wait(
                            step.expect, minimum_frame=reply.frame + 1
                        )
                        if second:
                            await send(self.state.latest, "DONE")
                            return
                    break
                if step.kind == "CLICK":
                    located = await self.state.locate(step.target)
                    if located is None:
                        self.grounding_failures += 1
                        self.history.append(
                            {
                                "kind": "CLICK",
                                "target": step.target,
                                "status": "unavailable",
                            }
                        )
                        if self.grounding_failures >= 2:
                            self.record(
                                {
                                    "event": "task_stopped",
                                    "reason": "grounding_unavailable_twice",
                                    "completed": False,
                                }
                            )
                            await send(self.state.latest, "UNAVAILABLE")
                            return
                        break
                    self.grounding_failures = 0
                    command, original = located
                else:
                    # Inputs after a preceding action are gated by its actual
                    # visible postcondition. A first text/key step additionally
                    # requires current evidence of its intended focused control.
                    if step.kind in ("TYPE", "PRESS", "HOTKEY") and (
                        not step.target
                        or not await self.state.wait(
                            step.target + " is visibly focused", timeout=4
                        )
                    ):
                        self.history.append(
                            {"kind": step.kind, "status": "focus_unverified"}
                        )
                        break
                    original = self.state.latest
                    command = step.kind + " " + step.text
                current = self.state.latest
                verb, _, args = command.partition(" ")
                if time.monotonic() - self.state.received > 1.5 or not consistent(
                    original.pixels, current.pixels, Decision(verb, args, "")
                ):
                    self.history.append({"kind": step.kind, "status": "target_changed"})
                    break
                result = await send(current, command)
                receipt = {
                    "kind": step.kind,
                    "status": result,
                    "frame": current.number,
                    "posted": result in ("input_posted", "executed"),
                }
                self.history.append(receipt)
                if result not in ("input_posted", "executed"):
                    break
                confirmation = await self.state.wait(
                    step.expect, minimum_frame=current.number + 1
                )
                self.review_frame(f"{index}-after", self.state.latest)
                receipt["confirmation"] = (
                    confirmation.record() if confirmation else None
                )
                receipt["status"] = (
                    "model_confirmed" if confirmation else "unverified_input"
                )
                self.record({"event": "input_confirmation", **receipt})
                if confirmation is None:
                    break
            await self._new_capture(self.state.latest.number)
        await send(self.state.latest, None)
