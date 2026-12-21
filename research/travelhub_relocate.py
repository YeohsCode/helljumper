"""Reconfirm both the control and its visual identity before reusing a detection."""

import asyncio
import io
import json

import cv2
import numpy as np

from .travelhub_anchors import anchor_patch
from .travelhub_context import StationaryContext
from .travelhub_grounding import RULES, SCHEMA, decode_point

PAIR = {
    "type": "object",
    "required": ["control", "anchor"],
    "properties": {"control": SCHEMA, "anchor": SCHEMA},
    "additionalProperties": False,
}
INSTRUCTIONS = (
    RULES
    + """
For control follow the requested target including any page or section restrictions.
For anchor choose a separate distinctive visible piece of text identifying which
page, card or row this control belongs to. Prefer its specific heading over any
generic button or repeated field label. For a checkbox prefer its adjacent text.
Give the center of this text, even if not clickable. If no suitable anchor is
visible mark only the anchor invisible. If control is absent mark both invisible."""
)


async def locate_pair(detector, image, target):
    buf = io.BytesIO()
    image.save(buf, format="PNG", compress_level=1)
    async with asyncio.timeout(detector.config.timeout_s):
        raw = await detector.session.complete(
            {"visual_target": target, "frame_size": image.size},
            INSTRUCTIONS,
            PAIR,
            png=buf.getvalue(),
        )
    obj = json.loads(raw)
    if set(obj) != set(PAIR["required"]):
        raise ValueError("Incomplete pair")
    point, anchor = (
        decode_point(json.dumps(obj[k]), image.size) for k in PAIR["required"]
    )
    return {
        "point_px": point,
        "anchor_px": anchor,
        "raw": raw,
        "transport": detector.session.last_call,
        "usage": detector.session.usage,
    }


def agrees(current, seed):
    return (
        current.shape == seed.shape
        and np.max(np.abs(current.astype(np.int16) - seed)) <= 40
    )


def translation(gray, template, center):
    """Accept only a unique, nearly identical patch, including its brightness."""
    h, w = template.shape
    scores = cv2.matchTemplate(gray, template, cv2.TM_CCOEFF_NORMED)
    _, best, _, (x, y) = cv2.minMaxLoc(scores)
    if best < 0.97 or not agrees(gray[y : y + h, x : x + w], template):
        return None
    scores[max(0, y - 6) : y + 7, max(0, x - 6) : x + 7] = -1
    if best - cv2.minMaxLoc(scores)[1] < 0.10:
        return None
    return (x + w // 2 - center[0], y + h // 2 - center[1])


class VerifiedTarget:
    def __init__(self, image, point, anchor):
        if abs(point[0] - anchor[0]) < 40 and abs(point[1] - anchor[1]) < 12:
            raise ValueError("Anchor includes the click point")
        self.control = StationaryContext(image, point)
        self.anchor = anchor
        self.text = anchor_patch(image, anchor).astype(np.uint8)

    def check(self, image):
        if image.size != self.control.core.size:
            return None, "resized"
        try:
            same = agrees(anchor_patch(image, self.anchor), self.text)
        except ValueError:
            same = False
        gray = np.asarray(image.convert("L"))
        x, y = self.control.point
        dx, dy = self.control.core.offset
        # Normalized correlation alone can still match a dimmed button.
        if same and agrees(
            gray[y - 8 : y + 8, x - 8 : x + 8],
            self.control.core.template[dy - 8 : dy + 8, dx - 8 : dx + 8],
        ):
            point = self.control.check(image)
            if point is not None:
                return point, "stationary"
        shift = translation(gray, self.text, self.anchor)
        if not shift or shift == (0, 0):
            return None, "unconfirmed"
        # Identical toolbars can occupy the header and footer. A small drift
        # must keep the candidate center within the original control patch.
        if abs(shift[0]) >= dx or abs(shift[1]) >= dy:
            return None, "large_shift"
        delta = translation(gray, self.control.core.template, self.control.point)
        if delta != shift:
            return None, "different_motion"
        return [
            a + b for a, b in zip(self.control.point, shift, strict=True)
        ], "translated"


def neighborhoods(image, seed):
    """Larger evidence required after a gap. No matching across viewport sizes."""
    patches = []
    for x, y in (seed.control.point, seed.anchor):
        area = (
            max(0, x - 128),
            max(0, y - 64),
            min(image.width, x + 128),
            min(image.height, y + 64),
        )
        patches.append(np.asarray(image.crop(area).convert("L")))
    return patches


class TargetCache:
    """Keep a bounded set of visual templates scoped to a single target and viewport."""

    def __init__(self, recent=False):
        self.recent = recent
        self.key = None
        self.seed = None
        self.history = []

    def match(self, image, target):
        key = (target, image.size)
        if key != self.key:
            reason = (
                "resized"
                if self.key and self.key[0] == target and self.seed
                else "initial"
            )
            self.key = key
            self.seed = None
            self.history.clear()
            return None, reason
        reason = "initial"
        if self.seed:
            point, reason = self.seed.check(image)
            if point is not None:
                return point, reason
        # Return to a previously observed layout only if the wider context of
        # BOTH patches agrees and the full stationary check passes again.
        hits = {}
        for seed, previous in self.history:
            if seed is self.seed:
                continue
            current = neighborhoods(image, seed)
            if all(agrees(a, b) for a, b in zip(current, previous, strict=True)):
                point, mode = seed.check(image)
                if point and mode == "stationary":
                    hits[tuple(point)] = seed
        self.seed = None
        if len(hits) == 1:
            ((point, self.seed),) = hits.items()
            return list(point), "restored"
        return None, "conflict" if hits else reason

    def remember(self, image, point, anchor):
        self.seed = None
        if point and anchor:
            try:
                self.seed = VerifiedTarget(image, point, anchor)
            except ValueError as exc:
                return str(exc)
            if self.recent:
                self.history.append((self.seed, neighborhoods(image, self.seed)))
                self.history = self.history[-3:]
        return None

    async def locate(self, detector, image, target):
        point, reason = self.match(image, target)
        if point is not None:
            return point, reason, None
        remote = await locate_pair(detector, image, target)
        point = remote["point_px"]
        rejection = self.remember(image, point, remote["anchor_px"])
        if rejection:
            remote["rejected_seed"] = rejection
        return point, reason, remote
