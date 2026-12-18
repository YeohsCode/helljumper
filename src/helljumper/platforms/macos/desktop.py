"""Locate controls in a selected window and dispatch verified AX actions."""

import asyncio
import time
import unicodedata
from collections import deque
from contextlib import aclosing
from dataclasses import dataclass

import ApplicationServices as AX
import Quartz as Q

from helljumper.harness.grounding import Region

from .capture import capture
from .recognition import recognize


@dataclass(frozen=True)
class Window:
    number: int
    pid: int
    bounds: tuple[float, float, float, float]


def windows():
    flags = Q.kCGWindowListOptionOnScreenOnly | Q.kCGWindowListExcludeDesktopElements
    for info in Q.CGWindowListCopyWindowInfo(flags, Q.kCGNullWindowID):
        if info.get("kCGWindowLayer") != 0:
            continue
        b = info["kCGWindowBounds"]
        if b["Width"] < 1 or b["Height"] < 1:
            continue
        yield (
            Window(
                int(info["kCGWindowNumber"]),
                int(info["kCGWindowOwnerPID"]),
                (b["X"], b["Y"], b["Width"], b["Height"]),
            ),
            str(info.get("kCGWindowOwnerName", "")),
        )


def window_by_id(number):
    for window, _ in windows():
        if window.number == number:
            return window
    raise ValueError("Window closed or no longer on screen")


def attr(element, key):
    error, value = AX.AXUIElementCopyAttributeValue(element, key, None)
    return None if error else value


def bounds(element):
    origin = attr(element, "AXPosition")
    size = attr(element, "AXSize")
    if origin is None or size is None:
        return None
    ok1, point = AX.AXValueGetValue(origin, AX.kAXValueCGPointType, None)
    ok2, dims = AX.AXValueGetValue(size, AX.kAXValueCGSizeType, None)
    if ok1 and ok2:
        return (*point, *dims)
    return None


def same_rect(a, b):
    return a is not None and all(abs(x - y) <= 1 for x, y in zip(a, b, strict=True))


def root_for(window):
    if not AX.AXIsProcessTrusted():
        raise PermissionError("Accessibility permission unavailable")
    app = AX.AXUIElementCreateApplication(window.pid)
    AX.AXUIElementSetMessagingTimeout(app, 0.4)
    matches = [
        w for w in attr(app, "AXWindows") or [] if same_rect(bounds(w), window.bounds)
    ]
    if len(matches) != 1:
        raise LookupError("No unique accessible window matches these bounds")
    return app, matches[0]


def ax_regions(window, *, include_fields=False):
    app, root = root_for(window)
    x, y, w, h = window.bounds
    queue = deque([root])
    seen = set()
    found = []
    deadline = time.monotonic() + 4
    while queue:
        if len(seen) >= 1500 or time.monotonic() > deadline:
            raise LookupError("Incomplete accessibility scan")
        node = queue.popleft()
        if node in seen:
            continue
        seen.add(node)
        role = attr(node, "AXRole")
        if role == "AXSecureTextField" or (
            not include_fields and role in ("AXTextField", "AXTextArea")
        ):
            continue
        queue.extend(attr(node, "AXChildren") or [])
        if node == root:
            continue
        labels = [attr(node, key) for key in ("AXTitle", "AXDescription")]
        if role == "AXStaticText":
            labels.append(attr(node, "AXValue"))
        labels = [
            str(value)
            for value in labels
            if isinstance(value, str) and 0 < len(value) <= 200
        ]
        if not labels:
            if include_fields and role in ("AXTextField", "AXTextArea", "AXComboBox"):
                labels = [role]
            else:
                continue
        rect = bounds(node)
        if not rect:
            continue
        l, t, width, height = rect
        box = ((l - x) / w, (t - y) / h, (l + width - x) / w, (t + height - y) / h)
        if not (0 <= box[0] < box[2] <= 1 and 0 <= box[1] < box[3] <= 1):
            continue
        found.append((node, role, [Region(name, box, 1.0, "ax") for name in labels]))
    return app, root, found


def label_key(text):
    return " ".join(unicodedata.normalize("NFKC", text).casefold().split())


def press(window, app, root, node, region, *, background=False):
    """Revalidate foreground, label, geometry and enabled state before one press."""
    if (not background and not attr(app, "AXFrontmost")) or attr(
        app, "AXFocusedWindow"
    ) != root:
        raise ValueError("Window lost focus")
    labels = [attr(node, key) for key in ("AXTitle", "AXDescription")]
    if region.text not in labels or not attr(node, "AXEnabled"):
        raise ValueError("Control name or enabled state changed")
    error, actions = AX.AXUIElementCopyActionNames(node, None)
    if error or "AXPress" not in actions:
        raise ValueError("Target does not support AXPress")
    x, y, w, h = window.bounds
    l, t, r, b = region.box
    if not same_rect(bounds(node), (x + l * w, y + t * h, (r - l) * w, (b - t) * h)):
        raise ValueError("Control moved")
    if window_by_id(window.number) != window or attr(node, "AXWindow") != root:
        raise ValueError("Target window changed")
    if AX.AXUIElementPerformAction(node, "AXPress"):
        raise RuntimeError("AXPress was not acknowledged. No retry.")


async def locate(number, label, source="auto", execute=False, required_role=None):
    key = label_key(label)
    if not key:
        raise ValueError("Expected a visible label")
    window = window_by_id(number)
    record = {"window": number, "status": "not_found", "pressed": False}
    if required_role and source == "ocr":
        raise ValueError("Roles require accessibility")
    if execute and source == "ocr":
        raise ValueError("OCR coordinates are observation only")
    if source != "ocr":
        try:
            app, root, controls = ax_regions(window)
        except (LookupError, PermissionError) as exc:
            if source == "ax" or execute or required_role:
                raise ValueError(str(exc)) from exc
            record["fallback"] = str(exc)
        else:
            hits = []
            for node, role, labels in controls:
                if required_role and role != required_role:
                    continue
                match = next((r for r in labels if label_key(r.text) == key), None)
                if match:
                    hits.append((node, role, match))
            if len(hits) > 1:
                return dict(record, status="ambiguous", matches=len(hits), source="ax")
            if hits:
                node, role, region = hits[0]
                if window_by_id(number) != window:
                    raise ValueError("Window changed during lookup")
                if execute:
                    initial = attr(node, "AXValue") if role == "AXCheckBox" else None
                    press(window, app, root, node, region)
                    if initial is not None:
                        for _ in range(10):
                            await asyncio.sleep(0.05)
                            current = attr(node, "AXValue")
                            if current is not None and current != initial:
                                record["verified_change"] = True
                                break
                        else:
                            record["verified_change"] = False
                return dict(
                    record,
                    status="sent" if execute else "located",
                    source="ax",
                    role=role,
                    point=region.center,
                    box=region.box,
                    pressed=execute,
                )
            if execute or source == "ax" or required_role:
                return dict(record, source="ax")
    async with (
        asyncio.timeout(5),
        aclosing(capture(1, number, max_width=None)) as stream,
    ):
        frame = await anext(stream)
    regions = recognize(frame.pixels, label=label)
    if window_by_id(number) != window:
        raise ValueError("Window changed during OCR")
    matches = [r for r in regions if label_key(r.text) == key and r.confidence >= 0.5]
    if len(matches) != 1:
        return dict(
            record,
            source="vision",
            matches=len(matches),
            status="ambiguous" if matches else "not_found",
        )
    return dict(
        record,
        status="located",
        source="vision",
        point=matches[0].center,
        box=matches[0].box,
    )


# Only named navigation commands. No arbitrary key sequences from generated text.
KEYS = {
    "enter": (36, 0),
    "select_all": (0, Q.kCGEventFlagMaskCommand),
    "backspace": (51, 0),
    "find": (3, Q.kCGEventFlagMaskCommand),
    "location": (37, Q.kCGEventFlagMaskCommand),
    "escape": (53, 0),
    "tab": (48, 0),
    "back_tab": (48, Q.kCGEventFlagMaskShift),
    "next_tab": (48, Q.kCGEventFlagMaskControl),
    "page_up": (116, Q.kCGEventFlagMaskSecondaryFn),
    "page_down": (121, Q.kCGEventFlagMaskSecondaryFn),
}


def require_focus(window, app, root, *, background=False):
    if (
        window_by_id(window.number) != window
        or (not background and not attr(app, "AXFrontmost"))
        or attr(app, "AXFocusedWindow") != root
        or not same_rect(bounds(root), window.bounds)
    ):
        raise ValueError("Target window is not focused or has moved")


async def window_action(
    number,
    *,
    focus=False,
    document=False,
    shortcut=None,
    text=None,
    scroll=None,
    background=False,
):
    window = window_by_id(number)
    app, root = root_for(window)
    report = {"window": number, "source": "ax", "status": "sent"}
    if focus:
        import AppKit

        running = AppKit.NSRunningApplication.runningApplicationWithProcessIdentifier_(
            window.pid
        )
        if not running or not running.activateWithOptions_(
            AppKit.NSApplicationActivateIgnoringOtherApps
        ):
            raise RuntimeError("Application activation failed")
        if AX.AXUIElementPerformAction(root, "AXRaise"):
            raise RuntimeError("Could not raise selected window")
        for _ in range(60):
            await asyncio.sleep(0.05)
            if attr(app, "AXFrontmost") and attr(app, "AXFocusedWindow") == root:
                break
        # Activation may move a window to the active Space/display. Resolve its
        # actual geometry again; later dispatch still requires unchanged bounds.
        current = window_by_id(number)
        if current.pid != window.pid:
            raise ValueError("Window owner changed during activation")
        window = current
        app, root = root_for(window)
        require_focus(window, app, root, background=background)
        return dict(report, action="focus", status="verified")
    require_focus(window, app, root, background=background)
    if document:
        # Stop at outer document roots, never focus an arbitrary child frame.
        queue = deque([root])
        matches = []
        for _ in range(1000):
            if not queue:
                break
            node = queue.popleft()
            if attr(node, "AXRole") == "AXWebArea":
                matches.append(node)
            else:
                queue.extend(attr(node, "AXChildren") or [])
        if queue or len(matches) != 1 or attr(matches[0], "AXWindow") != root:
            raise ValueError("No unique document in the selected window")
        require_focus(window, app, root, background=background)
        if AX.AXUIElementSetAttributeValue(matches[0], "AXFocused", True):
            raise RuntimeError("Cannot focus document")
        await asyncio.sleep(0.15)
        require_focus(window, app, root, background=background)
        if attr(app, "AXFocusedUIElement") != matches[0]:
            raise RuntimeError("Document did not gain focus")
        return dict(report, action="focus_document", status="verified")
    if text is not None:
        if not text or not text.isprintable():
            raise ValueError("Expected printable text without submit keys")
        field = attr(app, "AXFocusedUIElement")
        if (
            field is None
            or attr(field, "AXWindow") != root
            or attr(field, "AXRole") not in ("AXTextField", "AXTextArea", "AXComboBox")
            or attr(field, "AXSubrole") == "AXSecureTextField"
            or not attr(field, "AXEnabled")
        ):
            raise ValueError("Expected a focused, non-secure text control")
        require_focus(window, app, root, background=background)
        if attr(app, "AXFocusedUIElement") != field:
            raise ValueError("Focused field changed")
        if not Q.CGPreflightPostEventAccess():
            raise PermissionError("Posting input events unavailable")
        before = attr(field, "AXValue")
        selection = attr(field, "AXSelectedTextRange")
        if not isinstance(before, str) or selection is None:
            raise ValueError("Cannot verify the focused text selection")
        ok, selected = AX.AXValueGetValue(selection, AX.kAXValueCFRangeType, None)
        if not ok:
            raise ValueError("Cannot read the focused text selection")
        encoded = before.encode("utf-16-le")
        left, right = (
            int(selected.location) * 2,
            int(selected.location + selected.length) * 2,
        )
        expected = (encoded[:left] + text.encode("utf-16-le") + encoded[right:]).decode(
            "utf-16-le"
        )
        source = Q.CGEventSourceCreate(Q.kCGEventSourceStateHIDSystemState)
        down, up = [
            Q.CGEventCreateKeyboardEvent(source, 0, pressed)
            for pressed in (True, False)
        ]
        for event in (down, up):
            Q.CGEventKeyboardSetUnicodeString(
                event, len(text.encode("utf-16-le")) // 2, text
            )
        require_focus(window, app, root, background=background)
        if attr(app, "AXFocusedUIElement") != field:
            raise ValueError("Focused field changed before insertion")
        Q.CGEventPostToPid(window.pid, down)
        Q.CGEventPostToPid(window.pid, up)
        for _ in range(50):
            await asyncio.sleep(0.01)
            require_focus(window, app, root, background=background)
            if attr(field, "AXValue") == expected:
                return dict(report, source="quartz", action="insert", status="verified")
        raise RuntimeError(
            "Keyboard input was posted but the actual field value did not match; no retry"
        )
    if not Q.CGPreflightPostEventAccess():
        raise PermissionError("Posting input events unavailable")
    source = Q.CGEventSourceCreate(Q.kCGEventSourceStateHIDSystemState)
    if scroll is not None:
        field = attr(app, "AXFocusedUIElement")
        if field is not None and attr(field, "AXRole") in (
            "AXTextField",
            "AXSecureTextField",
            "AXComboBox",
        ):
            raise ValueError("Focus the document before scrolling")
        shortcut = {"up": "page_up", "down": "page_down"}[scroll]
    if shortcut not in KEYS:
        raise ValueError("Unsupported shortcut")
    code, flags = KEYS[shortcut]
    down, up = [
        Q.CGEventCreateKeyboardEvent(source, code, pressed) for pressed in (True, False)
    ]
    Q.CGEventSetFlags(down, flags)
    Q.CGEventSetFlags(up, flags)
    require_focus(window, app, root, background=background)
    try:
        Q.CGEventPostToPid(window.pid, down)
        await asyncio.sleep(0.04)
    finally:
        Q.CGEventPostToPid(window.pid, up)
    return dict(report, source="quartz", action=shortcut)
