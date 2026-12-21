"""One selected Mac window. Speech is optional and confined to interactive use."""

import asyncio
import io
import math
import time
from contextlib import aclosing
from dataclasses import replace
from pathlib import Path

from ..contracts import SessionConfig, UserCommand
from ..models.weights import MANIFEST
from ..provenance import execution_manifest
from ..streaming.backend import Backend
from ..streaming.live import live_samples
from .control import Control, Snapshot
from .decision import Config, Planner


async def dispatch(window, command, *, background=False):
    from ..platforms.macos import desktop as mac

    if mac.window_by_id(window.number) != window:
        raise ValueError("Selected window moved or closed")
    app, root = mac.root_for(window)
    mac.require_focus(window, app, root, background=background)
    verb, _, args = command.partition(" ")
    if verb == "CLICK":
        x, y = (int(n) / 1000 for n in args.split())
        app, root, items = mac.ax_regions(window, include_fields=True)
        targets = []
        for node, role, regions in items:
            if role not in (
                "AXButton",
                "AXCheckBox",
                "AXRadioButton",
                "AXLink",
                "AXMenuButton",
                "AXTextField",
                "AXTextArea",
                "AXComboBox",
            ):
                continue
            for region in regions:
                l, t, r, b = region.box
                if l <= x <= r and t <= y <= b:
                    targets.append((node, region, role))
                    break
        if len(targets) != 1:
            return "ambiguous_or_missing_control"
        node, region, role = targets[0]
        if role in ("AXTextField", "AXTextArea", "AXComboBox"):
            mac.require_focus(window, app, root, background=background)
            if mac.attr(node, "AXWindow") != root or not mac.attr(node, "AXEnabled"):
                return "field_unavailable"
            if mac.AX.AXUIElementSetAttributeValue(node, "AXFocused", True):
                return "field_focus_failed"
            for _ in range(40):
                mac.require_focus(window, app, root, background=background)
                if mac.attr(app, "AXFocusedUIElement") == node:
                    break
                await asyncio.sleep(0.01)
            else:
                return "field_focus_unconfirmed"
        else:
            mac.press(window, app, root, node, region, background=background)
    elif verb == "SCROLL" and args in ("UP", "DOWN"):
        await mac.window_action(
            window.number, scroll=args.lower(), background=background
        )
    elif verb == "TYPE" and args:
        await mac.window_action(window.number, text=args, background=background)
    elif command in (
        "PRESS tab",
        "PRESS escape",
        "HOTKEY shift+tab",
        "HOTKEY cmd+f",
        "PRESS enter",
        "HOTKEY cmd+a",
        "PRESS backspace",
    ):
        keys = {
            "PRESS tab": "tab",
            "PRESS escape": "escape",
            "HOTKEY shift+tab": "back_tab",
            "HOTKEY cmd+f": "find",
            "PRESS enter": "enter",
            "HOTKEY cmd+a": "select_all",
            "PRESS backspace": "backspace",
        }
        await mac.window_action(
            window.number, shortcut=keys[command], background=background
        )
    else:
        return "unsupported_action"
    return "executed"


async def assist(args, emit):
    from ..platforms.macos.capture import capture
    from ..platforms.macos.desktop import window_by_id
    from .voice import speech

    config = Config.read(
        args.config,
        model=args.decision_model,
        observer=args.observer,
        provider=args.decision_provider,
        mode=args.mode,
        max_calls=args.max_calls,
    )
    if args.start_only and config.mode != "stream":
        raise ValueError("--start-only requires --mode stream")
    if config.mode == "stream" and args.input_transport != "quartz":
        raise ValueError(
            "Stream control uses real keyboard/mouse events, not AX controls"
        )
    if config.mode == "direct":
        raise ValueError("Use hybrid or planner for window assistance")
    if args.compact and config.mode not in ("hybrid", "stream"):
        raise ValueError("Compact mode requires an active EfficientStream observer")
    planner = Planner(config)
    if not math.isfinite(args.seconds) or args.seconds <= 0:
        raise ValueError("--seconds must be positive and finite")
    if not 320 <= args.capture_width <= 3840:
        raise ValueError("--capture-width must be between 320 and 3840")
    window = window_by_id(args.window)
    observer = (
        Backend(
            config.observer,
            max_pixels=args.max_pixels,
            bits=args.bits,
            compact=args.compact,
            bridge_ms=1500,
        )
        if config.mode in ("hybrid", "stream")
        else None
    )
    generation = 0
    calls = 0
    active = None
    running = None
    ack = 0
    status = ""
    received = 0.0
    stop = asyncio.Event()
    scheduler = None
    review = None
    if args.review_dir:
        from .review import Review

        review = Review(args.review_dir)

    def record(row):
        nonlocal calls
        if row.get("event") == "decision":
            calls += 1
        emit(row)

    async def stream_frames():
        nonlocal received
        source = capture(4, args.window, max_width=args.capture_width)
        async with aclosing(
            live_samples(source, lambda: scheduler if active else None)
        ) as samples:
            async for frame, sampled, chunks in samples:
                if sampled:
                    if (
                        frame.window != window.number
                        or window_by_id(args.window) != window
                    ):
                        raise ValueError("Selected window changed")
                    received = frame.callback_ns / 1e9
                    payload = b""
                    if review:
                        buf = io.BytesIO()
                        frame.pixels.save(buf, format="PNG", compress_level=1)
                        payload = buf.getvalue()
                        review.capture(frame, payload)
                    active.update(
                        Snapshot(
                            frame.frame,
                            frame.pts_ms,
                            frame.pixels,
                            payload,
                            ack,
                            status,
                        )
                    )
                for chunk in chunks:
                    await observer.append(chunk)

    async def frames():
        if config.mode == "stream":
            return await stream_frames()
        nonlocal received
        n = 0
        start_time = time.monotonic()
        # ScreenCaptureKit can stop callbacks on a completely still window.
        # Reopen the same filter for a fresh sample instead of stamping old pixels.
        while True:
            async with aclosing(
                capture(4, args.window, max_width=args.capture_width)
            ) as stream:
                while True:
                    try:
                        frame = await asyncio.wait_for(anext(stream), 2.5 if n else 10)
                    except TimeoutError:
                        break
                    except StopAsyncIteration as exc:
                        raise RuntimeError("Window capture ended") from exc
                    if not active:
                        continue
                    if frame.window != args.window:
                        raise ValueError("Unexpected window capture")
                    if time.monotonic() - received < 0.22:
                        continue
                    if window_by_id(args.window).pid != window.pid:
                        raise ValueError("Window owner changed")
                    received = time.monotonic()
                    n += 1
                    frame = replace(
                        frame, frame=n, pts_ms=round((received - start_time) * 1000)
                    )
                    image = frame.pixels.convert("RGB")
                    buf = io.BytesIO()
                    image.save(buf, format="PNG", compress_level=1)
                    payload = buf.getvalue()
                    active.update(
                        Snapshot(n, frame.pts_ms, image, payload, ack, status)
                    )
                    if review:
                        review.capture(frame, payload)
                    if observer:
                        for chunk in scheduler.push(frame):
                            await observer.append(chunk)

    async def events():
        async for event in observer.events():
            if active and event.generation == generation:
                active.observe(event)
                emit(event.record(include_text=args.record_model_text))

    async def send(snapshot, command):
        nonlocal ack, status
        if command in ("STARTED", "UNAVAILABLE"):
            emit(
                {
                    "event": "step3_started"
                    if command == "STARTED"
                    else "stream_unavailable",
                    "input_posted": False,
                }
            )
            stop.set()
            return command.lower()
        if command is None or command == "DONE":
            emit(
                {
                    "event": (
                        "model_confirmed_completion"
                        if config.mode == "stream"
                        else "verified"
                    )
                    if command
                    else "decision_limit"
                }
            )
            stop.set()
            return
        if command == "WAIT":
            status = "wait"
        elif not args.execute:
            verb, _, value = command.partition(" ")
            emit(
                {
                    "event": "proposal",
                    "action": verb,
                    "args": value if verb != "TYPE" else "[hidden]",
                }
            )
            stop.set()
            return
        elif time.monotonic() - received > 1.5:
            status = "stale_frame"
        else:
            started_ns = time.monotonic_ns()
            if args.input_transport == "quartz":
                from ..platforms.macos.input import dispatch as post_input

                status = await post_input(window, command, background=args.background)
            else:
                status = await dispatch(window, command, background=args.background)
            emit(
                {
                    "event": "action",
                    "status": status,
                    "action": command.split(" ", 1)[0],
                    "started_ns": started_ns,
                    "returned_ns": time.monotonic_ns(),
                }
            )
        ack = snapshot.number
        return status

    async def interrupt():
        nonlocal active, running, calls
        if active:
            calls = active.calls
        active = None
        if running:
            running.cancel()
            await asyncio.gather(running, return_exceptions=True)
            running = None
        if observer and generation:
            await observer.cancel(generation)

    async def start(goal, group):
        nonlocal active, running, generation, scheduler
        if calls >= config.max_calls:
            stop.set()
            return
        await interrupt()
        generation += 1
        scheduler = observer.scheduler(4, 500) if observer else None
        if observer:
            await observer.instruct(
                UserCommand(
                    generation,
                    "Observe the visible interface and its changes. Read actual input values, open menus and modal text. Never infer values from a requested destination or task goal.",
                )
            )
        if config.mode == "stream":
            from .stream_control import StreamControl

            active = StreamControl(
                planner,
                goal,
                record,
                observer,
                start_only=args.start_only,
                review=review,
            )
        else:
            active = Control(planner, goal, record, observer, review)
        active.calls = calls
        running = group.create_task(active.run(send))

    async def listen(group):
        latest = args.instruction or ""
        async with aclosing(speech(args.voice_model, args.language)) as stream:
            async for kind, text in stream:
                if kind == "interrupt":
                    await interrupt()
                    emit({"event": "interrupted"})
                elif kind == "partial":
                    emit({"event": "voice_partial", "characters": len(text)})
                elif not text or text.strip(" 。.!！").casefold() in {
                    "stop",
                    "cancel",
                    "停止",
                    "取消",
                    "停下",
                }:
                    stop.set()
                    return
                else:
                    latest = (
                        (latest + "\nUser correction (takes priority): " + text)[-4000:]
                        if latest
                        else text
                    )
                    await start(latest, group)

    if not args.instruction and not args.voice_model:
        raise ValueError("Provide --instruction or --voice-model")
    if observer:
        await observer.start(SessionConfig("assist", capacity=2))
    if args.focus:
        from ..platforms.macos.desktop import window_action

        await window_action(args.window, focus=True)
        current = window_by_id(args.window)
        if current.pid != window.pid:
            raise ValueError("Selected window owner changed")
        window = current
    emit(
        {
            "event": "configuration",
            "mode": config.mode,
            "observer": config.observer if observer else None,
            "observer_bits": observer.bits if observer else None,
            "observer_compact": observer.compact if observer else None,
            "input_transport": args.input_transport,
            "planner_image_inputs": 0 if config.mode == "stream" else "per_call",
            "start_only": args.start_only,
            "background": args.background,
            "window_bounds": window.bounds,
            "max_pixels": args.max_pixels,
            "capture_width": args.capture_width,
            "provenance": execution_manifest(
                Path(__file__).resolve().parents[3],
                MANIFEST[config.observer] if observer else None,
            ),
        }
    )

    async def deadline():
        await asyncio.sleep(args.seconds)
        emit({"event": "time_limit", "seconds": args.seconds})
        stop.set()

    try:
        async with asyncio.TaskGroup() as group:
            workers = [group.create_task(frames())]
            workers.append(group.create_task(deadline()))
            if observer:
                workers.append(group.create_task(events()))
            if args.instruction:
                await start(args.instruction, group)
            if args.voice_model:
                workers.append(group.create_task(listen(group)))
            await stop.wait()
            for task in workers:
                task.cancel()
            await interrupt()
    finally:
        await planner.close()
        if observer:
            await observer.close()
