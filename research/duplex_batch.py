"""Use the pinned OpenBMB duplex session for live S/M trials or read-only controls."""

import argparse
import asyncio
import hashlib
import time
from functools import partial
from pathlib import Path

from .batch_probe import PAIRS
from .live_batch import CASES, BatchTrial
from .live_pair import PROMPT
from .live_unseen import schedule


class DuplexTrial(BatchTrial):
    def __init__(self, args):
        super().__init__(args)
        self.pending_pair = None
        self.partial_turn = False
        self.questions = 0

    def record(self, kind, **data):
        if kind == "config":
            data.update(
                instruction=PROMPT,
                control=self.args.control,
                duplex_files={
                    p.name: hashlib.sha256(p.read_bytes()).hexdigest()
                    for p in (
                        Path(__file__),
                        Path(__file__).with_name("batch_probe.py"),
                        Path("src/helljumper/models/minicpm_duplex.py"),
                        Path("src/helljumper/models/minicpm_int4.py"),
                    )
                },
            )
        if kind == "finish":
            data["text_units"] = self.questions
        super().record(kind, **data)

    async def load(self):
        await super().load()
        self.record(
            "runtime",
            backend="OpenBMB duplex",
            device="torch-mps-int4",
            anchor_tokens=self.model.anchor_tokens,
            tensors=self.model.tensors,
            force_listen_count=self.model.stream.force_listen_count,
        )

    async def query_pair(self, questions, minimum):
        # Only the observation loop touches the decoder. A timed-out query may
        # finish but its answer must never be delivered to another action.
        if self.pending_pair is not None:
            raise RuntimeError("Duplex question already pending")
        future = asyncio.get_running_loop().create_future()
        self.pending_pair = (minimum, questions, future)
        try:
            async with asyncio.timeout(8 if self.args.control else 3):
                return await future
        finally:
            self.pending_pair = None

    async def observation(self):
        loop = asyncio.get_running_loop()
        while True:
            frame = await self.queue.get()
            result = await loop.run_in_executor(
                self.executor,
                partial(self.model.advance, (frame,), trace_unmarked=True),
            )
            self.processed += 1
            age = (time.monotonic_ns() - frame.callback_ns) / 1e6
            was_partial = self.partial_turn
            self.partial_turn = not (result["end_of_turn"] or result["is_listen"])
            self.record(
                "update",
                age_ms=age,
                callback_ns=frame.callback_ns,
                phase=self.stage,
                continued=was_partial,
                **result,
            )
            if (
                not was_partial
                and result["response"]
                and result["end_of_turn"]
                and age <= 2500
            ):
                self.signal("duplex", frame.frame)
            pending = self.pending_pair
            if not pending or self.partial_turn or frame.frame < pending[0]:
                continue
            minimum, questions, future = pending
            answers = []
            for i, q in enumerate(questions):
                if future.done() or self.stop_requested.is_set():
                    break
                part = await loop.run_in_executor(
                    self.executor,
                    partial(self.model.advance, question=q, trace_unmarked=True),
                )
                self.questions += 1
                self.partial_turn = not (part["end_of_turn"] or part["is_listen"])
                self.record(
                    "followup",
                    minimum=minimum,
                    question=q,
                    index=i,
                    expired=future.done(),
                    **part,
                )
                if (
                    part["vision_embeddings"]
                    or part["frame"] != frame.frame
                    or part["commit"] != result["commit"]
                    or part["mode"] != "TEXT"
                ):
                    raise RuntimeError("Duplex source changed during text check")
                if self.partial_turn:
                    # Never use a continuation of this answer for the next question.
                    break
                answers.append(
                    {
                        "frame": part["frame"],
                        "pts_ms": part["pts_ms"],
                        "commit": part["commit"],
                        "window": part["window"],
                        "generation": part["generation"],
                        "page": None,
                        "callback_ns": frame.callback_ns,
                        "additional_vision_calls": part["vision_embeddings"],
                        "text": part["response"] or "",
                        "finish_reason": "unmarked"
                        if part["unmarked_text"] is not None
                        else "listen"
                        if part["is_listen"]
                        else "eos"
                        if part["response"]
                        else "empty",
                    }
                )
            if not future.done() and len(answers) == 2:
                future.set_result(answers)
            elif not future.done():
                self.record("incomplete", minimum=minimum)
                future.set_exception(TimeoutError("Incomplete duplex response"))

    async def interact(self):
        if not self.args.control:
            return await super().interact()
        self.stage = "control"
        await self.wait_for(
            lambda: self.processed >= max(3, self.model.stream.force_listen_count)
        )
        for index, pair in enumerate(PAIRS):
            minimum = self.latest.frame
            questions = [
                "Inspect only the latest visible screen. Is this condition visibly true now "
                f"for Location or restaurant? {claim} "
                "Answer only YES if directly visible, NO if contradicted, UNKNOWN otherwise."
                for claim in pair
            ]
            try:
                answers = await self.query_pair(questions, minimum)
            except TimeoutError:
                self.record("pair", index=index, minimum=minimum, status="unavailable")
            else:
                self.record("pair", index=index, minimum=minimum, answers=answers)
        self.stage = "control_finished"


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--window", type=int, required=True)
    p.add_argument("--region", type=int, nargs=4, required=True)
    p.add_argument("--run", choices=list(schedule(CASES)), required=True)
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--control", choices=("empty", "focus"))
    p.set_defaults(cases=CASES, driver="chrome", capacity=3, arm="duplex")
    args = p.parse_args()
    task = schedule(CASES)[args.run]
    args.city, args.goal, args.literal = task["key"], task["goal"], task["text"]
    if args.out.name != args.run or args.literal not in args.goal:
        p.error("Invalid run folder or literal")
    trial = DuplexTrial(args)
    if args.control:
        trial.ready.set()
    asyncio.run(trial.run_live())
