"""Track the requested supplier and verify the selected quote."""

import re

from helljumper.executor.guard import FixtureGuard


def instruction_target(text):
    """Extract the supplier from a quote-opening instruction."""
    match = re.fullmatch(
        r"(?:等(?:待)?报价单加载完成[，,后]*)?打开供应商([BC])的报价(?:单)?"
        r"(?:[。,.，]?如果出现重试提示[，,]?先告诉我)?[。.！!]?",
        "".join(text.upper().split()),
    )
    if not match:
        raise ValueError("仅支持打开供应商 B 或 C 的报价，未执行动作")
    return match[1]


class QuoteTask:
    def __init__(self, window, target="B"):
        self.guard = FixtureGuard(window)
        self.change(target)

    def change(self, target):
        self.guard.change(target)
        self.opened = None
        self.expected_id = None

    def observe(self, status, evidence, now_ms, send, detail=None):
        guard = self.guard
        if (
            guard.stopped.is_set()
            or evidence.generation != guard.generation
            or evidence.window != guard.window
        ):
            return "ignored"
        if status == "retry":
            self.change(None)
            return "notify_retry"
        if status == "detail":
            if self.opened is None or evidence.frame <= self.opened.frame:
                return "unverified"
            expected = self.expected_id
            self.change(None)
            return "verified" if expected and detail == expected else "wrong_detail"
        if status != "ready" or self.opened is not None:
            return "wait"
        if not guard.enqueue(evidence, f"open-{guard.generation}"):
            return "ignored"
        result = guard.dispatch(evidence, now_ms, send)
        if result == "sent":
            self.opened = evidence
            self.expected_id = detail
        return result
