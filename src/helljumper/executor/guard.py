"""Check task generation, window identity and evidence freshness before dispatch."""

from dataclasses import dataclass
from math import isfinite
from threading import Event, Lock


@dataclass(frozen=True)
class Evidence:
    generation: int
    window: int
    version: int
    frame: int
    observed_ms: int
    target: str
    enabled: bool
    bbox: tuple[float, float, float, float]


def global_center(bbox, origin, size_px, scale):
    left, top, right, bottom = bbox
    if not (0 <= left < right <= 1 and 0 <= top < bottom <= 1):
        raise ValueError("Invalid bounding box")
    if (
        not all(isfinite(v) for v in (*origin, *size_px, scale))
        or min(*size_px, scale) <= 0
    ):
        raise ValueError("Invalid window geometry")
    return (
        origin[0] + (left + right) * size_px[0] / (2 * scale),
        origin[1] + (top + bottom) * size_px[1] / (2 * scale),
    )


class FixtureGuard:
    def __init__(self, window):
        self.window = window
        self.lock = Lock()
        self.stopped = Event()
        self.stopped.set()
        self.generation = 0
        self.sent = set()
        self.pending = []

    def change(self, target=None):
        self.stopped.set()
        with self.lock:
            self.pending.clear()
            self.generation += 1
            self.target = target
            if target in ("B", "C"):
                self.stopped.clear()
            return self.generation

    def enqueue(self, evidence, key):
        with self.lock:
            if self.stopped.is_set() or evidence.generation != self.generation:
                return False
            self.pending.append((evidence, key))
            return True

    def dispatch(self, current, now_ms, send):
        """Only a synchronous, non-blocking fixture callback may be used as send."""
        with self.lock:
            if not self.pending:
                return "empty"
            evidence, key = self.pending.pop(0)
            if (
                self.stopped.is_set()
                or current != evidence
                or current.window != self.window
            ):
                return "stale"
            if (
                current.generation != self.generation
                or not 0 <= now_ms - current.observed_ms <= 300
            ):
                return "stale"
            if current.target != self.target or not current.enabled:
                return "blocked"
            try:
                global_center(current.bbox, (0, 0), (1, 1), 1)
            except ValueError:
                return "unlocated"
            intent = (self.generation, self.window, self.target)
            if key in self.sent or intent in self.sent:
                return "duplicate"
            if self.stopped.is_set():
                return "cancelled"
            self.sent.update((key, intent))
            send(current)
            return "sent"
