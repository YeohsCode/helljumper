"""One selected Mac window. Speech is optional and confined to interactive use."""

import asyncio
import io
import time
from contextlib import aclosing
from dataclasses import replace

from ..contracts import SessionConfig, UserCommand
from ..models.weights import MINICPM
from ..streaming.backend import Backend
from .control import Control, Snapshot
from .decision import Config, Planner


async def dispatch(window, command):
    from ..platforms.macos import desktop as mac

    if mac.window_by_id(window.number) != window:
        raise ValueError("Selected window moved or closed")
    app, root = mac.root_for(window)
    mac.require_focus(window, app, root)
    verb, _, args = command.partition(" ")
    if verb == "CLICK":
        x, y = (int(n) / 1000 for n in args.split())
        app, root, items = mac.ax_regions(window)
        targets = []
        for node, role, regions in items:
            if role not in (
                "AXButton",
                "AXCheckBox",
                "AXRadioButton",
                "AXLink",
                "AXMenuButton",
            ):
                continue
            for region in regions:
                l, t, r, b = region.box
                if l <= x <= r and t <= y <= b:
                    targets.append((node, region))
                    break
        if len(targets) != 1:
            return "ambiguous_or_missing_control"
        mac.press(window, app, root, *targets[0])
    elif verb == "SCROLL" and args in ("UP", "DOWN"):
        await mac.window_action(window.number, scroll=args.lower())
    elif verb == "TYPE" and args:
        await mac.window_action(window.number, text=args)
    elif command in ("PRESS tab", "PRESS escape", "HOTKEY shift+tab", "HOTKEY cmd+f"):
        keys = {
            "PRESS tab": "tab",
            "PRESS escape": "escape",
            "HOTKEY shift+tab": "back_tab",
            "HOTKEY cmd+f": "find",
        }
        await mac.window_action(window.number, shortcut=keys[command])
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
    if config.mode == "direct":
        raise ValueError("Use hybrid or planner for window assistance")
    planner = Planner(config)
    window = window_by_id(args.window)
    observer = (
        Backend(
            config.observer,
            max_pixels=230400 if config.observer == MINICPM else 518400,
            bridge_ms=1500,
        )
        if config.mode == "hybrid"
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

    def record(row):
        nonlocal calls
        if row.get("event") == "decision":
            calls += 1
        emit(row)

    async def frames():
        nonlocal received
        n = 0
        start_time = time.monotonic()
        # ScreenCaptureKit can stop callbacks on a completely still window.
        # Reopen the same filter for a fresh sample instead of stamping old pixels.
        while True:
            async with aclosing(capture(4, args.window, max_width=1920)) as stream:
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
                    active.update(
                        Snapshot(n, frame.pts_ms, image, buf.getvalue(), ack, status)
                    )
                    if observer:
                        for chunk in scheduler.push(frame):
                            await observer.append(chunk)

    async def events():
        async for event in observer.events():
            if active and event.generation == generation:
                active.observe(event)

    async def send(snapshot, command):
        nonlocal ack, status
        if command is None or command == "DONE":
            emit({"event": "verified" if command else "decision_limit"})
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
            status = await dispatch(window, command)
            emit(
                {
                    "event": "action",
                    "status": status,
                    "action": command.split(" ", 1)[0],
                }
            )
        ack = snapshot.number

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
        generation += 1
        scheduler = observer.scheduler(4, 500) if observer else None
        if observer:
            await observer.instruct(UserCommand(generation, goal))
        active = Control(planner, goal, record, observer)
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
    try:
        async with asyncio.TaskGroup() as group:
            workers = [group.create_task(frames())]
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
