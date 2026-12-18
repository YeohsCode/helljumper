"""Couple an asynchronous visual observer to a slower, single-flight planner."""

import asyncio
from collections import deque
from dataclasses import dataclass
from time import monotonic, monotonic_ns

from PIL import Image, ImageChops

from .decision import Decision


@dataclass(frozen=True)
class Snapshot:
    number: int
    ms: int
    pixels: Image.Image
    png: bytes
    ack: int = 0
    status: str = ""


def wait_preview(image):
    return image.resize((160, 90), Image.Resampling.BOX)


def visible_change(before, after):
    """Wake on a page change or a compact update such as a newly enabled button."""
    r, g, b = ImageChops.difference(before, after).split()
    diff = ImageChops.lighter(r, ImageChops.lighter(g, b))
    mask = diff.point(lambda value: 255 if value >= 32 else 0)
    if mask.histogram()[255] >= 144:
        return True
    return mask.resize((16, 9), Image.Resampling.BOX).getextrema()[1] >= 102


def observation_current(number, frames, target):
    original = next((image for n, image in reversed(frames) if n == number), None)
    return original is not None and not visible_change(original, wait_preview(target))


def consistent(before, after, command):
    # Ignore minor animation but never blindly attach a slow decision to a newer frame.
    if before.size != after.size:
        return False
    delta = ImageChops.difference(before, after)
    r, g, b = delta.split()
    peak = ImageChops.lighter(r, ImageChops.lighter(g, b))

    def changed(region, ratio):
        return sum(region.histogram()[25:]) > ratio * region.width * region.height

    # A photo or animation elsewhere on the page can finish loading during
    # planning. Only a single click can use the local context exception.
    global_change = changed(peak, 0.012)
    if global_change and (command.action != "CLICK" or changed(peak, 0.20)):
        return False
    if command.action in ("CLICK", "RIGHT_CLICK", "DOUBLE_CLICK", "DRAG"):
        nums = command.args.split()
        if len(nums) != (4 if command.action == "DRAG" else 2):
            return False
        if any(
            not v.isascii() or not v.isdigit() or len(v) > 4 or int(v) > 1000
            for v in nums
        ):
            return False
        w, h = before.size
        for x, y in zip(nums[::2], nums[1::2]):
            x = round(int(x) * (w - 1) / 1000)
            y = round(int(y) * (h - 1) / 1000)
            if global_change:
                # Require the surrounding quarter-width, quarter-height patch
                # to stay stable as well as the small hit region below.
                dx, dy = max(64, w // 8), max(48, h // 8)
                nearby = peak.crop(
                    (max(0, x - dx), max(0, y - dy), min(w, x + dx), min(h, y + dy))
                )
                if changed(nearby, 0.005):
                    return False
            if changed(
                peak.crop(
                    (max(x - 32, 0), max(y - 24, 0), min(w, x + 32), min(h, y + 24))
                ),
                0.02,
            ):
                return False
    return True


class Control:
    def __init__(self, planner, goal, record, observer=None, review=None):
        self.planner = planner
        self.observer = observer
        self.review = review
        self.config = planner.config
        self.goal = goal
        self.record = record
        self.latest = None
        self.changed = asyncio.Event()
        self.observed = asyncio.Event()
        self.observations = deque(maxlen=6)
        self.history = deque(maxlen=8)
        self.calls = 0
        self.reset_frame = 0
        self.last_update = None
        self.refresh_ms = None
        self.dropped = 0
        self.scene = None
        self.scene_size = None
        self.visual_frames = deque(maxlen=128)

    def update(self, snapshot):
        if self.config.mode == "hybrid" and self.observer is not None:
            preview = wait_preview(snapshot.pixels)
            # Capture can be several frames ahead of the inference worker.
            # Invalidate old text before the worker reports its own refresh.
            if self.scene is None:
                self.scene = preview
            elif self.scene_size != snapshot.pixels.size or visible_change(
                self.scene, preview
            ):
                self.scene = preview
                # Pixel motion invalidates currentness, not temporal evidence.
                # Model-confirmed page refreshes still discard old page text.
                self.record(
                    {
                        "event": "capture_change",
                        "frame": snapshot.number,
                        "pts_ms": snapshot.ms,
                    }
                )
            self.scene_size = snapshot.pixels.size
            self.visual_frames.append((snapshot.number, preview))
        self.latest = snapshot
        self.changed.set()

    def observe(self, event):
        if event.frame < self.reset_frame:
            return
        if event.event == "gap":
            self.dropped += event.metrics.get("dropped", 0)
            return
        if event.metrics.get("reset") or event.metrics.get("page_refresh"):
            self.observations.clear()
            self.reset_frame = event.frame
            self.refresh_ms = (
                event.pts_ms if event.metrics.get("page_refresh") else None
            )
        self.last_update = (event.frame, event.pts_ms, event.event)
        self.observed.set()
        if (
            event.raw
            and event.raw.strip().lower()
            not in {"none", "null", "noop", "no_op", "no action"}
            and event.event not in ("Silence", "Standby")
        ):
            self.observations.append(
                (event.frame, event.pts_ms, event.raw[:256], "spontaneous")
            )

    async def wait_for_observer(self, deadline):
        # A change can occur while the previous probe is decoding. A late frame
        # from that generation cannot satisfy the new page's readiness event.
        while self.reset_frame and not self.observed.is_set():
            try:
                async with asyncio.timeout_at(deadline):
                    await self.observed.wait()
            except TimeoutError:
                self.record({"event": "probe", "status": "observer_behind"})
                return False
        return True

    async def supplement(self):
        if self.observer is None or self.config.mode != "hybrid":
            return
        # Share one time budget between waiting for a sampled frame, decoding
        # a probe, and waiting for a new page if it changes during the probe.
        deadline = asyncio.get_running_loop().time() + 2.5
        if not await self.wait_for_observer(deadline):
            return
        if (
            self.observations
            and self.latest.ms - self.observations[-1][1] <= 4000
            and self.observation_current(self.observations[-1][0], self.latest)
        ):
            return
        start = monotonic()
        try:
            async with asyncio.timeout_at(deadline):
                result = await self.observer.probe(self.reset_frame)
        except TimeoutError:
            self.record({"event": "probe", "status": "timeout"})
            return
        if result is None:
            await self.wait_for_observer(deadline)
            return
        number, ms, text = result
        text = text.strip()
        status = "accepted"
        if number < self.reset_frame or not 0 <= self.latest.ms - ms <= 2500:
            status = "stale"
        elif not text or text.startswith(("</Silence>", "</Standby>")):
            status = "empty"
        else:
            self.observations.append((number, ms, text[:256], "prompted"))
        if status == "stale":
            await self.wait_for_observer(deadline)
        self.record(
            {
                "event": "probe",
                "frame": number,
                "status": status,
                "latency_ms": round((monotonic() - start) * 1000),
            }
        )

    async def fresh(self, after, ack=0):
        while (
            self.latest is None or self.latest.number <= after or self.latest.ack < ack
        ):
            self.changed.clear()
            await self.changed.wait()
        return self.latest

    async def wait_for_change(self, original):
        # Compare to the actual request image, including updates during inference.
        baseline = wait_preview(original.pixels)
        sample = self.latest
        try:
            async with asyncio.timeout(self.config.wait_heartbeat_s):
                while sample.pixels.size == original.pixels.size:
                    if visible_change(baseline, wait_preview(sample.pixels)):
                        break
                    sample = await self.fresh(sample.number)
                return "changed"
        except TimeoutError:
            return "heartbeat"

    def observation_current(self, number, frame):
        return observation_current(number, self.visual_frames, frame.pixels)

    async def ask(self, frame, verify=False):
        self.calls += 1
        context = {
            "goal": self.goal,
            "mode": "verify" if verify else "plan",
            "screen_size": list(frame.pixels.size),
            "time_ms": frame.ms,
        }
        if not verify:
            context["actions"] = list(self.history)
            if self.config.mode == "hybrid":
                stream = {"dropped_since_plan": self.dropped}
                self.dropped = 0
                if self.last_update:
                    number, ms, kind = self.last_update
                    stream.update(frame=number, lag_ms=frame.ms - ms, event=kind)
                if self.refresh_ms is not None:
                    stream["last_refresh_ms"] = self.refresh_ms
                context["stream"] = stream
                current, historical = [], []
                for number, ms, text, source in self.observations:
                    if not 0 <= frame.ms - ms <= 4000:
                        continue
                    scope = (
                        "current"
                        if self.observation_current(number, frame)
                        else "historical"
                    )
                    item = {
                        "frame": number,
                        "ms": ms,
                        "text": text,
                        "source": source,
                        "scope": scope,
                    }
                    (current if scope == "current" else historical).append(item)
                context["observations"] = current
                context["historical_observations"] = historical
                context["observer_status"] = (
                    "current"
                    if current
                    else "historical_only"
                    if historical
                    else "no_text"
                )
        supplied = context.get("observations", []) + context.get(
            "historical_observations", []
        )
        if self.review:
            self.review.prepare(self.calls, frame, supplied)
        request_ns = monotonic_ns()
        start = monotonic()
        reply = await self.planner.decide(frame.png, context)
        reply_ns = monotonic_ns()
        latency = round((monotonic() - start) * 1000)
        current = self.latest or frame
        if self.review:
            self.review.finish(self.calls, reply, current)
        self.record(
            {
                "event": "decision",
                "mode": context["mode"],
                "model": self.config.model,
                "provider": self.config.provider,
                "frame": frame.number,
                "pts_ms": frame.ms,
                "call": self.calls,
                "observations": len(supplied),
                "current_observations": len(context.get("observations", [])),
                "historical_observations": len(
                    context.get("historical_observations", [])
                ),
                "observer_status": context.get("observer_status"),
                "request_ns": request_ns,
                "reply_ns": reply_ns,
                "observation_sources": [
                    {
                        "source": item["source"],
                        "scope": item["scope"],
                        "age_ms": frame.ms - item["ms"],
                    }
                    for item in supplied
                ],
                "reply_frame": current.number,
                "changed_during_call": current.pixels.size != frame.pixels.size
                or visible_change(
                    wait_preview(frame.pixels), wait_preview(current.pixels)
                ),
                **({"stream": context["stream"]} if "stream" in context else {}),
                "action": reply.action,
                "usage": getattr(self.planner, "usage", {}),
                "latency_ms": latency,
            }
        )
        return reply

    async def run(self, send):
        if self.config.mode == "hybrid":
            try:
                await asyncio.wait_for(self.observed.wait(), 2.0)
            except TimeoutError:
                pass  # Raw images remain available when the local observer lags.
        last = -1
        previous = None
        while self.calls < self.config.max_calls:
            await self.fresh(last)
            await self.supplement()
            original = self.latest
            reply = await self.ask(original)
            current = await self.fresh(original.number)
            reason = None
            if reply.action != "WAIT" and not consistent(
                original.pixels, current.pixels, reply
            ):
                reason = "scene_changed"
            elif reply.action == "DONE":
                if not reply.evidence.strip() or self.calls >= self.config.max_calls:
                    reason = "no_confirmation"
                else:
                    verify_frame = current
                    check = await self.ask(verify_frame, verify=True)
                    current = await self.fresh(verify_frame.number)
                    if (
                        check.action != "DONE"
                        or not check.evidence.strip()
                        or not consistent(verify_frame.pixels, current.pixels, check)
                    ):
                        reason = "unconfirmed"
            elif (
                previous
                and reply.action != "WAIT"
                and reply.command == previous[0]
                and consistent(previous[1], current.pixels, reply)
            ):
                reason = "repeat_on_unchanged_screen"
            if reason:
                self.record(
                    {"event": "blocked", "frame": current.number, "reason": reason}
                )
                self.history.append({"action": reply.action, "status": reason})
                reply = Decision("WAIT", "", "")
            await send(current, reply.command)
            last = current.number
            acknowledged = await self.fresh(last, ack=last)
            if reply.action == "DONE" and acknowledged.status == "executed":
                return
            if reply.action != "WAIT":
                self.history.append(
                    {"action": reply.command, "status": acknowledged.status}
                )
                if acknowledged.status in ("executed", "input_posted"):
                    previous = (reply.command, current.pixels)
                    self.observations.clear()
                    self.last_update = None
                    self.refresh_ms = None
                    self.reset_frame = acknowledged.number
            await asyncio.sleep(self.config.interval_s)
            if (
                reply.action == "WAIT"
                and not reason
                and self.calls < self.config.max_calls
                and self.config.wait_heartbeat_s
            ):
                start = monotonic()
                resumed = await self.wait_for_change(original)
                self.record(
                    {
                        "event": "wait_resume",
                        "reason": resumed,
                        "call": self.calls,
                        "frame": self.latest.number,
                        "wait_ms": round((monotonic() - start) * 1000),
                    }
                )
        await send(await self.fresh(last), None)
