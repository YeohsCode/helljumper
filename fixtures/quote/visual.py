"""Map video predictions to the AppKit content view."""

import time
from hashlib import blake2b

import AppKit as A

from helljumper.executor.guard import Evidence
from helljumper.harness.quote import QuoteTask
from helljumper.harness.vision import parse_reading


def signature(frame):
    return (
        frame.window,
        frame.pixels.size,
        frame.scale,
        blake2b(frame.pixels.tobytes(), digest_size=16).digest(),
    )


def point_action(window, box, guide):
    view = window.contentView()
    width, height = view.bounds().size
    l, t, r, b = box
    if not (0 <= l < r <= 1 and 0 <= t < b <= 1):
        raise ValueError("Outside content view")
    if guide:
        border = A.NSBox.alloc().initWithFrame_(
            (
                (l * width - 4, (1 - b) * height - 4),
                ((r - l) * width + 8, (b - t) * height + 8),
            )
        )
        border.setBoxType_(A.NSBoxCustom)
        border.setTitlePosition_(A.NSNoTitle)
        border.setFillColor_(A.NSColor.clearColor())
        border.setBorderColor_(A.NSColor.systemGreenColor())
        border.setBorderWidth_(3)
        border.setCornerRadius_(6)
        view.addSubview_(border)
        return
    # Resolve the predicted point within this view.
    p = view.convertPoint_toView_(
        ((l + r) * width / 2, (1 - (t + b) / 2) * height), view.superview()
    )
    receiver = view.hitTest_(p)
    if (
        not isinstance(receiver, A.NSButton)
        or not receiver.isEnabled()
        or receiver.action() not in (b"open:", "open:")
    ):
        raise RuntimeError("No clickable surface at predicted point")
    receiver.performClick_(None)


class VisualTask:
    def __init__(self, window, guide=False, *, task=None):
        self.window = window
        self.guide = guide
        self.task = task or QuoteTask(window.windowNumber())

    def apply(self, event, source, fresh):
        guard = self.task.guard
        if guard.stopped.is_set() or event.generation != guard.generation:
            return {"result": "cancelled"}
        reading = parse_reading(event.raw, guard.target)
        if reading.state in ("wait", "unknown"):
            return {"result": "wait", "read": reading.state}
        if (
            source is None
            or event.frame != source.frame
            or event.window != guard.window
            or signature(source) != signature(fresh)
            or not 0 <= fresh.pts_ms - source.pts_ms <= 1500
        ):
            return {"result": "stale"}
        record = {
            "generation": guard.generation,
            "frame": fresh.frame,
            "read": reading.state,
            "box": reading.box,
            "fixture_response": reading.text,
        }
        if self.guide and reading.state == "ready":
            point_action(self.window, reading.box, True)
            return dict(record, result="guide")
        evidence = Evidence(
            guard.generation,
            fresh.window,
            fresh.frame,
            fresh.frame,
            time.monotonic_ns() // 1_000_000,
            guard.target,
            reading.state == "ready",
            reading.box or (0, 0, 0, 0),
        )

        def dispatch(e):
            moment = time.monotonic_ns()
            point_action(self.window, e.bbox, False)
            record["dispatch_ns"] = moment

        try:
            outcome = self.task.observe(
                reading.state,
                evidence,
                time.monotonic_ns() // 1_000_000,
                dispatch,
                detail=reading.detail,
            )
        except RuntimeError as exc:
            if str(exc) != "No clickable surface at predicted point":
                raise
            outcome = "miss"
        return dict(record, result=outcome)
