"""Read-only actual Mac video/cache and persistent-planner integration check."""

import argparse
import asyncio
import io
import json
import time
import traceback
from contextlib import aclosing
from dataclasses import replace
from pathlib import Path

from helljumper.contracts import SessionConfig, UserCommand
from helljumper.harness.control import Snapshot
from helljumper.harness.decision import Config, Planner
from helljumper.harness.plan import plan_state
from helljumper.models.weights import MANIFEST
from helljumper.platforms.macos.capture import capture
from helljumper.platforms.macos.desktop import window_by_id
from helljumper.provenance import execution_manifest
from helljumper.streaming.backend import Backend
from helljumper.streaming.state import VideoState


async def run(args):
    args.out.mkdir(parents=True, exist_ok=False)
    journal = (args.out / "events.jsonl").open("x", buffering=1)

    def record(row):
        journal.write(json.dumps(row, ensure_ascii=False) + "\n")

    report = {
        "scope": "read-only real live macOS TravelHub video/cache and real persistent text-only planner; no input or task acceptance",
        "score": None,
        "language_linear_bits": args.bits,
        "max_pixels": args.max_pixels,
        "accepted": False,
        "status": "starting",
        "queries": [],
        "plans": [],
        "provenance": execution_manifest(
            Path(__file__).resolve().parents[1], MANIFEST["efficientstream-mlx"]
        ),
    }
    window = window_by_id(args.window)
    if window.bounds[0] >= 0:
        raise ValueError(
            "This diagnostic requires the selected non-primary-display TravelHub window"
        )
    report["window"] = {
        "number": window.number,
        "pid": window.pid,
        "bounds": window.bounds,
    }
    backend = Backend(
        "efficientstream-mlx",
        bits=args.bits,
        max_pixels=args.max_pixels,
        bridge_ms=1500,
    )
    planner = Planner(Config.read(Path("helljumper.toml")))
    state = VideoState(backend, record)
    started = False
    try:
        await backend.start(SessionConfig("video-state-check", capacity=2))
        started = True
        await backend.instruct(
            UserCommand(
                1,
                "Observe the current visible interface and changes. Read actual input values and modal text. Do not infer anything from a task goal.",
            )
        )
        sampler = backend.scheduler(4, 500)
        origin = time.monotonic()

        async def frames():
            number = 0
            received = 0
            while True:
                async with aclosing(
                    capture(4, args.window, max_width=args.capture_width)
                ) as stream:
                    while True:
                        try:
                            frame = await asyncio.wait_for(
                                anext(stream), 3 if number else 10
                            )
                        except TimeoutError:
                            break
                        if time.monotonic() - received < 0.22:
                            continue
                        if window_by_id(args.window) != window:
                            raise ValueError("Selected window moved or changed")
                        received = time.monotonic()
                        number += 1
                        frame = replace(
                            frame,
                            frame=number,
                            pts_ms=round((received - origin) * 1000),
                        )
                        image = frame.pixels.convert("RGB")
                        output = io.BytesIO()
                        image.save(output, format="PNG", compress_level=1)
                        if number == 1:
                            (args.out / "initial.png").write_bytes(output.getvalue())
                        state.update(
                            Snapshot(number, frame.pts_ms, image, output.getvalue())
                        )
                        for chunk in sampler.push(frame):
                            await backend.append(chunk)

        async def events():
            async for event in backend.events():
                record(event.record(include_text=True))

        async with asyncio.TaskGroup() as group:
            workers = [group.create_task(frames()), group.create_task(events())]
            try:
                async with asyncio.timeout(120):
                    while state.latest is None:
                        await asyncio.sleep(0.05)
                    for question in (
                        "Quote the current destination search input text. Distinguish placeholder from entered text.",
                        "Quote the title and close-button label of any currently visible modal. If none is visible, say NONE.",
                    ):
                        reply = await state.query(question, timeout=4)
                        report["queries"].append(reply.record())
                    report["location"] = bool(
                        await state.locate("the destination search input field")
                    )
                    for turn in range(2):
                        reply = await state.query(
                            "Quote one prominent current page label or modal title.",
                            timeout=4,
                        )
                        if reply.status != "available":
                            raise RuntimeError(
                                "No current real video evidence for planner check"
                            )
                        context = {
                            "video_state": reply.record(),
                            "receipts": [],
                            "platform": "macOS",
                        }
                        if turn == 0:
                            context["goal"] = (
                                "Observe TravelHub without executing inputs. Ask a precise visible-state question if needed."
                            )
                        began = time.monotonic_ns()
                        steps, raw = await plan_state(
                            planner, context, "video-state-check:1"
                        )
                        report["plans"].append(
                            {
                                "raw": raw,
                                "step_count": len(steps),
                                "latency_ms": (time.monotonic_ns() - began) / 1e6,
                                "transport": dict(planner.session.last_call),
                                "usage": dict(planner.usage),
                            }
                        )
                    if any(
                        q["additional_vision_calls"] != 0 for q in report["queries"]
                    ):
                        raise RuntimeError("Cache questions encoded new images")
                    plans = report["plans"]
                    if plans[0]["transport"]["thread_id"] != plans[1]["transport"][
                        "thread_id"
                    ] or [p["transport"]["session_turn"] for p in plans] != [1, 2]:
                        raise RuntimeError(
                            "Planner did not preserve its actual task thread"
                        )
                    if any(p["transport"]["image_inputs"] != 0 for p in plans):
                        raise RuntimeError("State-only planner received an image")
                    report["condition_checks"] = []

                    async def judge(condition, evidence):
                        steps, raw = await plan_state(
                            planner,
                            {
                                "request_type": "verify_condition",
                                "condition": condition,
                                "video_state": evidence.record(),
                            },
                            "video-state-check:1",
                        )
                        row = {
                            "condition": condition,
                            "evidence": evidence.record(),
                            "raw": raw,
                            "confirmed": steps[0].kind == "CONFIRMED",
                            "transport": dict(planner.session.last_call),
                        }
                        report["condition_checks"].append(row)
                        record({"event": "condition_judgment", **row})
                        return row["confirmed"]

                    state.judge = judge
                    for condition in (
                        "the search controls include a Search button",
                        "the destination input field contains Paris",
                    ):
                        answer = await state.wait(condition, timeout=6)
                        record(
                            {
                                "event": "condition_wait_result",
                                "condition": condition,
                                "result": answer.record() if answer else None,
                            }
                        )
                    report["status"] = "executed_read_only_integration"
            finally:
                for worker in workers:
                    worker.cancel()
    except Exception as error:  # noqa: BLE001 - preserve actual failures
        report.update(
            status="unavailable_or_failed",
            error=f"{type(error).__name__}: {error}",
            traceback=traceback.format_exception(error),
        )
    finally:
        await planner.close()
        if started:
            await backend.cancel(1)
            try:
                await backend.close()
            except Exception as error:  # noqa: BLE001 - retain cleanup faults
                report.update(status="unavailable_or_failed", cleanup_error=str(error))
        (args.out / "report.json").write_text(
            json.dumps(report, ensure_ascii=False, indent=2) + "\n"
        )
        journal.close()
    print(
        json.dumps(
            {"status": report["status"], "out": str(args.out)}, ensure_ascii=False
        )
    )
    return report["status"] == "executed_read_only_integration"


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--window", type=int, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument(
        "--max-pixels", type=int, choices=(230400, 518400), default=230400
    )
    parser.add_argument("--bits", type=int, choices=(4, 8, 16), default=4)
    parser.add_argument("--capture-width", type=int, default=1280)
    args = parser.parse_args()
    raise SystemExit(0 if asyncio.run(run(args)) else 2)
