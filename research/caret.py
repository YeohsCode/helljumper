"""Identify periodic local changes without modifying the stream or approving input."""

from collections import deque

from PIL import ImageChops


class CaretObserver:
    def __init__(self):
        self.last = None
        self.changed = False
        self.transitions = deque(maxlen=3)

    def observe(self, frame):
        self.changed = False
        previous, self.last = self.last, frame.pixels
        if (
            previous is None
            or frame.discontinuity
            or previous.size != frame.pixels.size
        ):
            self.transitions.clear()
            return None
        if frame.idle:
            return None
        box = ImageChops.difference(previous, frame.pixels).getbbox()
        if not box:
            return None
        self.changed = True
        left, top, right, bottom = box
        w, h = right - left, bottom - top
        if w >= h or w * h > frame.pixels.width * frame.pixels.height * 0.001:
            self.transitions.clear()
            return None
        a = previous.crop(box).tobytes()
        b = frame.pixels.crop(box).tobytes()
        if self.transitions:
            time, last_box, old, new = self.transitions[-1]
            if (box, a, b) != (
                last_box,
                new,
                old,
            ) or not 300 <= frame.pts_ms - time <= 800:
                self.transitions.clear()
        self.transitions.append((frame.pts_ms, box, a, b))
        if len(self.transitions) == 3:
            return box
        return None


def changed_after_input(deltas, anchor, source, start_ns):
    """A delayed commit may describe a blink from before the actual input."""
    return start_ns is not None and any(
        anchor < frame <= source and callback_ns >= start_ns
        for frame, callback_ns in deltas
    )
