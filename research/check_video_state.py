"""Read-only actual Mac video/cache and persistent-planner integration check."""

import argparse
import asyncio
import hashlib
import json
import time
from contextlib import aclosing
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
from helljumper.streaming.live import live_samples
from helljumper.streaming.state import VideoState
from research.live_window import display_for_test


def private_record(value):
    """Keep timing, counters and answer fingerprints, never the generated text."""
    if isinstance(value, list):
        return [private_record(v) for v in value]
    if not isinstance(value, dict):
        return value
    data = {}
    for key, item in value.items():
        if key in ("raw", "answer", "evidence", "comparison") and isinstance(item, str):
            data[key + "_sha256"] = hashlib.sha256(item.encode()).hexdigest()
        elif key != "token_ids":
            data[key] = private_record(item)
    return data


async def run(args):
    window = window_by_id(args.window)
    display = display_for_test(window)
    args.out.mkdir(parents=True, exist_ok=False)
    journal = (args.out / "events.jsonl").open("x", buffering=1)

    def record(row):
        if row.get("event") == "state_query":
            print(json.dumps(row, ensure_ascii=False), flush=True)
        journal.write(json.dumps(private_record(row), ensure_ascii=False) + "\n")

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
    report["display"] = display
    report["window"] = {
        "number": window.number,
        "pid": window.pid,
        "bounds": window.bounds,
    }
    counts = dict.fromkeys(
        (
            "delivered",
            "sampled",
            "capture_losses",
            "idle",
            "discontinuities",
            "submitted",
            "committed",
            "gaps",
        ),
        0,
    )
    report.update(
        capture="ScreenCaptureKit",
        region=args.region,
        target_fps=4,
        observe_seconds=args.observe_seconds,
        chunk_ms=args.chunk_ms,
        counts=counts,
        compact=args.compact,
    )
    if args.local_only:
        report["scope"] = (
            "EfficientStream local-only live window observation. No planner or inputs."
        )
    backend = Backend(
        "efficientstream-mlx",
        bits=args.bits,
        compact=args.compact,
        max_pixels=args.max_pixels,
        bridge_ms=1500,
    )
    planner = (
        None
        if args.local_only
        else Planner(Config.read(Path("helljumper.toml"), model="gpt-6.1-terra"))
    )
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
        sampler = backend.scheduler(4, args.chunk_ms)

        async def frames():
            source = capture(
                4, args.window, max_width=args.capture_width, region=args.region
            )
            async with aclosing(live_samples(source, lambda: sampler)) as samples:
                async for frame, sampled, chunks in samples:
                    if frame is not None:
                        counts["delivered"] += 1
                        counts["idle"] += int(frame.idle)
                        counts["discontinuities"] += int(bool(frame.discontinuity))
                        if (frame.discontinuity or "").startswith("capture_dropped_"):
                            counts["capture_losses"] += int(
                                frame.discontinuity.rsplit("_", 1)[1]
                            )
                        if frame.window != args.window:
                            raise RuntimeError("Unexpected window")
                    if sampled:
                        if (
                            window_by_id(args.window) != window
                            or display_for_test(window) != display
                        ):
                            raise ValueError("Selected window moved or changed")
                        counts["sampled"] += 1
                        state.update(
                            Snapshot(frame.frame, frame.pts_ms, frame.pixels, b"")
                        )
                    for chunk in chunks:
                        await backend.append(chunk)
                        counts["submitted"] += len(chunk.frames)

        async def events():
            async for event in backend.events():
                if event.event == "gap":
                    counts["gaps"] += event.metrics["dropped"]
                else:
                    counts["committed"] += len(event.metrics["frames"])
                record(event.record(include_text=True))

        async def probe():
            while state.latest is None:
                await asyncio.sleep(0.05)
            for question in (
                "Quote the current destination search input text. Distinguish placeholder from entered text.",
                "Quote the title and close-button label of any currently visible modal. If none is visible, say NONE.",
            ):
                reply = await state.query(question, timeout=5)
                report["queries"].append(reply.record())
            deadline = time.monotonic() + args.observe_seconds
            while time.monotonic() < deadline:
                await asyncio.sleep(min(1, deadline - time.monotonic()))
                reply = await state.query(
                    "Quote one prominent current page label or modal title.", timeout=5
                )
                report["queries"].append(reply.record())
            report["location"] = bool(
                await state.locate("the destination search input field")
            )
            if any(q["additional_vision_calls"] != 0 for q in report["queries"]):
                raise RuntimeError("Cache questions encoded new images")
            if args.local_only:
                report["status"] = (
                    "observed_local"
                    if all(r["status"] == "available" for r in report["queries"])
                    else "unavailable_or_failed"
                )
                return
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
                steps, raw = await plan_state(planner, context, "video-state-check:1")
                report["plans"].append(
                    {
                        "raw": raw,
                        "source": reply.record(),
                        "request_ns": began,
                        "reply_ns": time.monotonic_ns(),
                        "step_count": len(steps),
                        "latency_ms": (time.monotonic_ns() - began) / 1e6,
                        "transport": dict(planner.session.last_call),
                        "usage": dict(planner.usage),
                    }
                )
            plans = report["plans"]
            if plans[0]["transport"]["thread_id"] != plans[1]["transport"][
                "thread_id"
            ] or [p["transport"]["session_turn"] for p in plans] != [1, 2]:
                raise RuntimeError("Planner did not preserve its actual task thread")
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

        async with asyncio.TaskGroup() as group:
            workers = [group.create_task(frames()), group.create_task(events())]
            try:
                async with asyncio.timeout(120):
                    await probe()
            finally:
                for worker in workers:
                    worker.cancel()
    except Exception as error:  # noqa: BLE001 - preserve actual failures
        import traceback

        traceback.print_exception(error)
        report.update(
            status="unavailable_or_failed",
            error=type(error).__name__,
        )
    finally:
        if planner:
            await planner.close()
        if started:
            await backend.cancel(1)
            try:
                await backend.close()
            except Exception as error:  # noqa: BLE001 - retain cleanup faults
                report.update(
                    status="unavailable_or_failed", cleanup_error=type(error).__name__
                )
        counts.update(
            unsampled=counts["delivered"] - counts["sampled"],
            pending_samples=counts["sampled"] - counts["submitted"],
            unresolved_at_stop=counts["submitted"]
            - counts["committed"]
            - counts["gaps"],
        )
        (args.out / "report.json").write_text(
            json.dumps(private_record(report), ensure_ascii=False, indent=2) + "\n"
        )
        journal.close()
    print(
        json.dumps(
            {"status": report["status"], "out": str(args.out)}, ensure_ascii=False
        )
    )
    return report["status"] in ("executed_read_only_integration", "observed_local")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--region", type=int, nargs=4, metavar=("X", "Y", "W", "H"))
    parser.add_argument("--window", type=int, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument(
        "--max-pixels", type=int, choices=(230400, 518400), default=230400
    )
    parser.add_argument("--bits", type=int, choices=(4, 8, 16), default=4)
    parser.add_argument("--observe-seconds", type=int, choices=range(61), default=10)
    parser.add_argument("--local-only", action="store_true")
    parser.add_argument("--compact", action="store_true")
    parser.add_argument("--chunk-ms", type=int, choices=(500, 1000), default=1000)
    parser.add_argument("--capture-width", type=int, default=1280)
    args = parser.parse_args()
    raise SystemExit(0 if asyncio.run(run(args)) else 2)
