"""Matched TravelHub arms. One live SCK source, Terra vision and plans in every arm."""

import argparse
import asyncio
import hashlib
import json
import secrets
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import aclosing
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread

from helljumper.contracts import SessionConfig, UserCommand
from helljumper.harness.control import consistent
from helljumper.harness.decision import Decision
from helljumper.models.weights import DEFAULT_OBSERVER, MANIFEST, MINICPM
from helljumper.platforms.macos.capture import capture
from helljumper.platforms.macos.desktop import window_by_id
from helljumper.streaming.backend import Backend
from helljumper.streaming.live import live_samples
from helljumper.streaming.scheduler import ChunkScheduler

from .live_window import display_for_test
from .travelhub_events import changed
from .travelhub_grounding import decode_point
from .travelhub_pair import Trial

PROMPT = "Watch the visible interface continuously. Report visible changes to editable fields, menus and overlays. Do not plan actions or infer the user's goal."
ORIGIN = "http://127.0.0.1:18524"
PAGE = """<!doctype html><title>Live action relay</title>
<button>Continue</button><pre role="status">READY</pre>
<button id="stop">Stop</button>
<label>Driver timing<input maxlength="128"></label>
<script>
const button=document.querySelector('button'), statusBox=document.querySelector('pre');
let receipt=0, stopped=false;
document.querySelector('#stop').onclick=async()=>{
 stopped=true;button.disabled=true;statusBox.textContent='stopping';
 try {
   const r=await fetch('/next',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({key:'KEY',receipt:-1})});
   statusBox.textContent=r.ok?'cancelled':'error';
 }catch(e){statusBox.textContent='error'}
};
button.onclick=async()=>{
 button.disabled=true;statusBox.textContent='waiting';
 try {
   const field=document.querySelector('input');
   const timing=field.value?JSON.parse(field.value):null;
   field.value='';
   const r=await fetch('/next',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({key:'KEY',receipt,timing})});
   if(!r.ok)throw Error('Relay failed');
   const data=await r.json();
   if(stopped)return;
   statusBox.textContent=JSON.stringify(data);
   if(data.status==='proposal'){ receipt=data.id;button.disabled=false; }
 }catch(e){if(!stopped)statusBox.textContent='error'}
};
</script>"""


def valid_timing(timing, receipt):
    """Driver offsets in milliseconds from proposal. Never infer a successful action."""
    return (
        isinstance(timing, list)
        and len(timing) == 5
        and all(type(t) is int for t in timing)
        and timing[0] == receipt
        and 0 <= timing[1] <= timing[2] <= timing[3] <= timing[4] <= 10000
    )


def serve(trial):
    """Only receipts cross from the browser. Never request a screenshot."""
    key = secrets.token_hex(16)
    loop = asyncio.get_running_loop()

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def respond(self, content, typ):
            self.send_response(200)
            self.send_header("Content-Type", typ)
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(content)))
            self.end_headers()
            self.wfile.write(content)

        def do_GET(self):
            if self.path != "/" or self.headers.get("Host") != "127.0.0.1:18524":
                return self.send_error(404)
            self.respond(
                PAGE.replace("KEY", key).replace("READY", trial.args.out.name).encode(),
                "text/html",
            )

        def do_POST(self):
            if self.path != "/next" or self.headers.get("Origin") != ORIGIN:
                return self.send_error(403)
            length = int(self.headers.get("Content-Length", "0"))
            if not 0 < length < 256:
                return self.send_error(400)
            data = json.loads(self.rfile.read(length))
            if data.get("key") != key or type(data.get("receipt")) is not int:
                return self.send_error(403)
            fut = asyncio.run_coroutine_threadsafe(
                trial.next_action(data["receipt"], data.get("timing")), loop
            )
            try:
                result = fut.result(timeout=160)
            except (TimeoutError, ValueError):
                fut.cancel()
                return self.send_error(409)
            self.respond(json.dumps(result).encode(), "application/json")

    server = ThreadingHTTPServer(("127.0.0.1", 18524), Handler)
    Thread(target=server.serve_forever, daemon=True).start()
    return server


class LiveTrial(Trial):
    caret = None

    def __init__(self, args):
        super().__init__(args.out, args.arm, args.city)
        self.args = args
        self.window = window_by_id(args.window)
        self.display = display_for_test(self.window)
        self.ready = asyncio.Event()
        self.responses = asyncio.Queue()
        self.ack = asyncio.Event()
        self.expected = 0
        self.origin = None
        self.capture_stats = {}
        self.model = None
        self.executor = None
        self.queue = asyncio.Queue(maxsize=1)
        self.signals = []
        self.samples = 0
        self.processed = 0
        self.skipped = 0
        self.calls = 0
        self.tokens = 0
        self.wakes = []
        self.stop_requested = asyncio.Event()
        self.stage = "load"
        if (
            self.config.model != "gpt-6.1-terra"
            or not self.detector.session
            or not self.planner.session
        ):
            raise RuntimeError("Terra stdio is required")

    def record(self, kind, **data):
        # Only keep metrics and hashes of real answers.
        if "raw" in data:
            raw = data.pop("raw")
            data["output_sha256"] = hashlib.sha256(raw.encode()).hexdigest()
            self.calls += 1
            self.tokens += data["usage"]["totalTokens"]
            if kind == "visual_index":
                info = json.loads(raw)
                data.update(
                    menu_open=info["menu_open"],
                    empty=not info["value"],
                    city_matches=info["value"] == self.city,
                    options=len(info["options"]),
                )
            elif kind == "plan":
                data["steps"] = [s["kind"] for s in json.loads(raw)["steps"]]
                data["frame"] = data.pop("context")["video_state"]["frame"]
        super().record(kind, **data)
        if kind in ("plan", "visual_index", "wake", "finish", "loaded"):
            print(kind, data, flush=True)

    async def next_action(self, receipt, timing=None):
        if receipt == -1:
            self.stop_requested.set()
            self.record(
                "cancel", last_proposal=self.received_id, receipts=self.expected - 1
            )
            self.ready.set()
            return {"status": "cancelled"}
        if self.stop_requested.is_set():
            raise ValueError("Cancelled")
        if receipt != self.expected:
            raise ValueError("Out of order receipt")
        if (
            receipt
            and getattr(self.args, "require_timing", False)
            and not valid_timing(timing, receipt)
        ):
            raise ValueError("Invalid driver timing")
        self.expected += 1
        if receipt:
            if timing is not None and valid_timing(timing, receipt):
                # The local driver reports millisecond offsets, rounded at both
                # ends. Exclude the ambiguous first millisecond.
                self.input_start_ns = self.proposed_ns + (timing[2] + 1) * 1_000_000
                self.record(
                    "driver",
                    id=receipt,
                    received_ms=timing[1],
                    input_start_ms=timing[2],
                    input_end_ms=timing[3],
                    checked_ms=timing[4],
                )
            self.record("receipt", id=receipt, frame=self.latest.frame)
            self.ack.set()
        else:
            self.ready.set()
        return await self.responses.get()

    async def wait_for_stop(self):
        await self.stop_requested.wait()
        raise InterruptedError("Stopped at the input relay")

    async def advance(self, step, point, original):
        n = self.received_id + 1
        if (
            n in (1, 3)
            and step.kind == "CLICK"
            and decode_point(json.dumps(point), original.pixels.size)
        ):
            request = Decision("CLICK", f"{point['x']} {point['y']}", point["label"])
        elif n == 2 and step.kind == "TYPE" and step.text == self.city:
            request = Decision("TYPE", self.city, step.expect)
        else:
            raise ValueError("Out of scope action")
        return await self.dispatch(request, original)

    async def dispatch(self, request, original):
        if self.stop_requested.is_set():
            raise InterruptedError("Stopped at the input relay")
        n = self.received_id + 1
        self.anchor = self.latest
        if time.monotonic_ns() - self.anchor.callback_ns > 1_500_000_000:
            raise ValueError("Stream frame too old before input")
        if not consistent(original.pixels, self.anchor.pixels, request) or changed(
            original.pixels, self.anchor.pixels
        ):
            raise ValueError("Scene changed before input")
        self.received_id = n
        self.input_start_ns = None
        self.ack.clear()
        self.signals.clear()
        self.stage = f"action-{n}"
        sent = time.monotonic_ns()
        self.proposed_ns = sent
        self.record(
            "proposal",
            id=n,
            frame=self.anchor.frame,
            source=original.frame,
            action=request.action,
        )
        await self.responses.put(
            {
                "status": "proposal",
                "id": n,
                "action": request.action,
                "args": request.args,
                "at": time.time(),
            }
        )
        async with asyncio.timeout(10):
            await self.ack.wait()
        ack_frame = self.latest.frame
        ack_ns = time.monotonic_ns()
        async with asyncio.timeout(6):
            await self.wait_for(
                lambda: (
                    bool(self.signals)
                    or (
                        (self.arm == "timer" or getattr(self, "timer_enabled", False))
                        and self.latest.frame > ack_frame
                        and self.latest.callback_ns >= ack_ns + 1_000_000_000
                    )
                )
            )
            if not self.signals:
                self.signal("timer", self.latest.frame)
            source, frame, ns = self.signals[0]
            self.wakes.append(source)
            self.record(
                "wake",
                id=n,
                source=source,
                frame=frame,
                anchor=self.anchor.frame,
                delay_ms=(ns - sent) / 1e6,
                from_ack_ms=(ns - ack_ns) / 1e6,
            )
            # Read only post-receipt frames, after the same settling interval in all arms.
            await self.wait_for(
                lambda: (
                    self.latest.frame > ack_frame
                    and self.latest.callback_ns > ack_ns
                    and self.latest.callback_ns > ns + 450_000_000
                )
            )
        self.stage = f"verify-{n}"
        return self.latest

    def signal(self, kind, frame):
        if self.anchor and frame > self.anchor.frame and not self.signals:
            self.signals.append((kind, frame, time.monotonic_ns()))
            self.new.set()

    async def load(self):
        if self.arm == "efficient":
            self.model = Backend(DEFAULT_OBSERVER, bits=4, compact=True, bridge_ms=1500)
            await self.model.start(SessionConfig("paired-window", capacity=2))
            await self.model.instruct(UserCommand(1, PROMPT))
        elif self.arm == "duplex":
            from helljumper.models.minicpm_duplex import DuplexSession

            self.executor = ThreadPoolExecutor(max_workers=1)
            self.model = await asyncio.get_running_loop().run_in_executor(
                self.executor, DuplexSession, PROMPT
            )

    async def observation(self):
        if self.arm == "efficient":
            async for e in self.model.events():
                m = e.metrics
                self.processed += len(m.get("frames", []))
                self.skipped += m.get("dropped", 0)
                active = bool(
                    m.get("page_refresh")
                    or e.event in ("Observe", "Summary", "Response")
                )
                self.record(
                    "update",
                    frame=e.frame,
                    pts_ms=e.pts_ms,
                    commit=m.get("commit"),
                    event=e.event,
                    refresh=m.get("page_refresh"),
                    generation=e.generation,
                    phase=self.stage,
                    encoded=m.get("encoded_frames"),
                    idle=m.get("idle_frames"),
                    page=m.get("page_index"),
                    comparison=(e.comparison or {}).get("answer"),
                    extra_vision=(e.comparison or {}).get("additional_vision_calls"),
                    frames=m.get("frames"),
                    age_ms=m.get("callback_to_commit_ms"),
                    reset=m.get("reset"),
                    gap=m.get("dropped", 0),
                )
                if active and m.get("callback_to_commit_ms", 1e9) <= 2500:
                    self.signal("efficient", e.frame)
        elif self.arm == "duplex":
            while True:
                frame = await self.queue.get()
                result = await asyncio.get_running_loop().run_in_executor(
                    self.executor, self.model.advance, (frame,)
                )
                age = (time.monotonic_ns() - frame.callback_ns) / 1e6
                self.processed += 1
                response = result["response"]
                self.record(
                    "update",
                    frame=frame.frame,
                    pts_ms=frame.pts_ms,
                    commit=result["commit"],
                    frames=result["frames"],
                    age_ms=age,
                    listen=result["is_listen"],
                    complete=result["end_of_turn"],
                    vision=result["vision_embeddings"],
                    response=bool(response),
                    token=result["generated_ids"][0],
                )
                if response and result["end_of_turn"] and age <= 2500:
                    self.signal("duplex", frame.frame)

    async def produce(self):
        source = capture(
            4,
            self.window.number,
            region=self.args.region,
            capture_fps=12,
            stats=self.capture_stats,
            queue_capacity=getattr(self.args, "capacity", 3),
        )
        schedule = ChunkScheduler(4, 500)
        async with aclosing(live_samples(source, lambda: schedule)) as samples:
            async for frame, sampled, chunks in samples:
                if frame is not None:
                    if frame.discontinuity:
                        self.record(
                            "discontinuity",
                            frame=frame.frame,
                            reason=frame.discontinuity,
                        )
                    if sampled:
                        if (
                            window_by_id(self.window.number) != self.window
                            or display_for_test(self.window) != self.display
                        ):
                            raise ValueError("Window changed")
                        self.samples += 1
                        if self.arm == "duplex":
                            if self.queue.full():
                                self.queue.get_nowait()
                                self.skipped += 1
                            self.queue.put_nowait(frame)
                    if self.origin is None:
                        self.origin = frame.callback_ns
                        self.record(
                            "first", size=frame.pixels.size, callback=self.origin
                        )
                    self.latest = frame
                    if self.caret is not None:
                        box = self.caret.observe(frame)
                        if box or (
                            getattr(self.args, "require_timing", False)
                            and self.caret.changed
                        ):
                            self.record(
                                "caret_candidate" if box else "other_delta",
                                callback_ns=frame.callback_ns,
                                frame=frame.frame,
                                pts_ms=frame.pts_ms,
                                box=box,
                            )
                    self.sequence += 1
                    if (
                        self.anchor
                        and not self.signals
                        and changed(self.anchor.pixels, frame.pixels)
                    ):
                        self.signal("pixels", frame.frame)
                    self.new.set()
                if self.arm == "efficient":
                    for chunk in chunks:
                        await self.model.append(chunk)

    async def run_live(self):
        server = serve(self)
        begin = time.monotonic()
        outcome = "failed"
        error = None
        try:
            checkpoint = {"efficient": DEFAULT_OBSERVER, "duplex": MINICPM}.get(
                self.arm
            )
            self.record(
                "config",
                arm=self.arm,
                city=self.city,
                region=self.args.region,
                window=self.window.number,
                display=self.display,
                model=self.config.model,
                revision=MANIFEST[checkpoint]["revision"] if checkpoint else None,
            )
            await self.load()
            self.record("loaded", seconds=time.monotonic() - begin)
            await asyncio.wait_for(self.ready.wait(), 200)
            self.state = "running"
            self.stage = "initial"
            async with asyncio.timeout(145), asyncio.TaskGroup() as tasks:
                workers = [
                    tasks.create_task(self.produce()),
                    tasks.create_task(self.observation()),
                    tasks.create_task(self.wait_for_stop()),
                ]
                try:
                    await self.interact()
                    outcome = "confirmed"
                finally:
                    for task in workers:
                        task.cancel()
        except Exception as exc:  # noqa: BLE001 - archive failed trials
            while isinstance(exc, BaseExceptionGroup):
                exc = exc.exceptions[0]
            error = f"{type(exc).__name__}: {exc}"
            print(error, flush=True)
            outcome = "failed"
        finally:
            elapsed = (time.monotonic_ns() - self.origin) / 1e9 if self.origin else None
            self.record(
                "finish",
                outcome=outcome,
                stage=self.stage,
                error=error,
                elapsed=elapsed,
                calls=self.calls,
                tokens=self.tokens,
                wakes=self.wakes,
                received=self.sequence,
                sampled=self.samples,
                processed=self.processed,
                skipped=self.skipped,
                **self.capture_stats,
            )
            await self.responses.put(
                {
                    "status": outcome,
                    "stage": self.stage,
                    "calls": self.calls,
                    "seconds": elapsed,
                    "wakes": self.wakes,
                }
            )
            await self.planner.close()
            await self.detector.close()
            if self.arm == "efficient" and self.model and hasattr(self.model, "task"):
                await self.model.cancel(1)
                await self.model.close()
            if self.executor:
                self.executor.shutdown()
                if self.model:
                    self.model.close()
            server.shutdown()
            server.server_close()
            self.log.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--arm", choices=("pixel", "efficient", "duplex"), required=True
    )
    parser.add_argument("--city", required=True)
    parser.add_argument("--region", type=int, nargs=4, required=True)
    parser.add_argument("--window", type=int, required=True)
    parser.add_argument("--out", type=Path, required=True)
    asyncio.run(LiveTrial(parser.parse_args()).run_live())
