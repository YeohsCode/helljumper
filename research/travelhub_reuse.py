"""Within-trial pixel continuity for a stationary, visually grounded text field."""

import cv2
import numpy as np


def difference(a, b):
    if a.shape != b.shape:
        raise ValueError("Viewport changed")
    return (cv2.absdiff(a, b).max(axis=2) > 40).astype(np.uint8)


def components(mask):
    joined = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, np.ones((5, 5), np.uint8))
    return cv2.connectedComponentsWithStats(joined)[2][1:].tolist()


def inside(box, point):
    x, y, w, h = box
    return x <= point[0] < x + w and y <= point[1] < y + h


def unique_box(matches):
    if len(matches) != 1:
        raise ValueError("Missing or ambiguous tracked region")
    return matches[0]


def caret(mask):
    _, _, w, h = cv2.boundingRect(mask)
    return 1 <= w <= 3 and h >= max(8, mask.shape[0] // 4) and mask.sum() >= h * 0.7


class FieldTrack:
    def __init__(self, home, focused, point):
        self.home = np.asarray(home)
        mask = difference(self.home, np.asarray(focused))
        self.box = unique_box(
            [
                r[:4]
                for r in components(mask)
                if inside(r[:4], point) and r[2] > 2 * r[3] and r[3] >= 20
            ]
        )
        x, y, w, h = self.box
        pad = max(4, h // 10)
        self.inner = (slice(y + pad, y + h - pad), slice(x + pad, x + w - pad))
        self.initial = self.home[self.inner]
        if not inside((x + pad, y + pad, w - 2 * pad, h - 2 * pad), point):
            raise ValueError("Detection outside input interior")
        self.panel = self.open_regions(mask)
        self.off = None
        self.on = None

    def open_regions(self, mask):
        x, y, w, h = self.box
        ring = mask[y : y + h, x : x + w]
        edges = [
            ring[:4].any(0),
            ring[-4:].any(0),
            ring[:, :4].any(1),
            ring[:, -4:].any(1),
        ]
        if min(float(edge.mean()) for edge in edges) < 0.85:
            raise ValueError("Focus outline lost")
        return unique_box(
            [
                r[:4]
                for r in components(mask)
                if abs(r[0] - x) < h / 2
                and y + h <= r[1] <= y + 2 * h
                and abs(r[2] - w) < h
                and r[3] >= h
                and r[4] > 0.4 * w * h
            ]
        )

    def focus(self, frame):
        pixels = np.asarray(frame.pixels)
        if self.open_regions(difference(self.home, pixels)) != self.panel:
            raise ValueError("Panel moved during focus check")
        delta = difference(self.initial, pixels[self.inner])
        if not delta.any():
            self.off = frame.frame
        elif caret(delta):
            self.on = frame.frame
        else:
            raise ValueError("Field content changed before typing")
        return self.off is not None and self.on is not None

    def bind_value(self, frame, field, option):
        pixels = np.asarray(frame.pixels)
        panel = self.open_regions(difference(self.home, pixels))
        if not inside(self.box, field) or not inside(panel, option):
            raise ValueError("Detection not in tracked field and dropdown")
        self.typed = pixels[self.inner].copy()
        delta = difference(self.initial, self.typed)
        if delta.sum() < self.box[3] or caret(delta):
            raise ValueError("No distinct input content")
        self.typed_frame = frame.frame
        self.clear_value = self.clear_frame = None
        self.typed_panel = panel
        x, y, w, h = panel
        self.rows = (slice(y, y + h), slice(x, x + w))
        self.suggestions = pixels[self.rows].copy()
        self.other_phase = None

    def retain(self, frame):
        pixels = np.asarray(frame.pixels)
        if (
            self.open_regions(difference(self.home, pixels)) != self.typed_panel
            or difference(self.suggestions, pixels[self.rows]).any()
        ):
            raise ValueError("Suggestion panel changed")
        current = pixels[self.inner]
        delta = difference(self.typed, current)
        if delta.any():
            if not caret(delta) or (
                self.other_phase is not None
                and difference(self.other_phase, current).any()
            ):
                raise ValueError("Value changed after detection")
            self.other_phase = current.copy()
            if current[delta > 0].mean() > self.typed[delta > 0].mean():
                self.clear_value, self.clear_frame = current.copy(), frame.frame
            else:
                self.clear_value, self.clear_frame = self.typed, self.typed_frame
        return self.clear_frame is not None

    def closed(self, frame):
        if self.clear_frame is None:
            raise ValueError("No caret-free typed frame")
        pixels = np.asarray(frame.pixels)
        mask = difference(self.home, pixels)
        mask[self.inner] = 0
        if mask.any() or difference(self.clear_value, pixels[self.inner]).any():
            raise ValueError("Background not restored or displayed value changed")
