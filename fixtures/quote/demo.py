"""Run the AppKit quote demo with visual or control-based actions."""

import argparse
import json
import sys
import time

import AppKit as A
import Foundation as F
from app import Fixture
from objc import super

from helljumper.executor.guard import Evidence
from helljumper.harness.quote import QuoteTask, instruction_target


def finish_demo():
    A.NSApp.stop_(None)
    # A timer calling stop: needs an event to wake the AppKit event loop.
    event = A.NSEvent.otherEventWithType_location_modifierFlags_timestamp_windowNumber_context_subtype_data1_data2_(
        A.NSEventTypeApplicationDefined, (0, 0), 0, 0, 0, None, 0, 0, 0
    )
    A.NSApp.postEvent_atStart_(event, True)


class Demo(Fixture):
    def change_(self, sender):
        self.task.change("C")
        if self.stream:
            self.stream.change(self.task.guard)
        self.report_("retarget")

    def stop_(self, sender):
        self.task.change(None)
        if self.stream:
            self.stream.change(self.task.guard)
        self.report_("stopped")

    def report_(self, result):
        print(
            json.dumps(
                {
                    "source": "fixture_api",
                    "result": result,
                    "generation": self.task.guard.generation,
                    "monotonic_ns": time.monotonic_ns(),
                }
            ),
            file=sys.stderr,
            flush=True,
        )

    def tick_(self, timer):
        guard = self.task.guard
        if guard.stopped.is_set():
            return
        self.tick_count += 1
        if self.window.attachedSheet() and "失败" not in self.status.stringValue():
            return
        if self.stream and self.task.opened is None and not self.window.attachedSheet():
            try:
                if not self.stream.poll(self.window, guard):
                    return
            except Exception as exc:  # noqa: BLE001 - never escape the AppKit timer callback
                self.report_("inference_failed")
                print(exc, file=sys.stderr, flush=True)
                self.stop_(None)
                return
        # A model event only requests a fresh check. Resolve the current target
        # and the enabled state on the main thread immediately before dispatch.
        button = next(b for b in self.buttons if chr(b.tag()) == guard.target)
        status = self.status.stringValue()
        now = time.monotonic_ns() // 1000000
        (x, y), (w, h) = button.frame()
        box = (x / 640, 1 - (y + h) / 360, (x + w) / 640, 1 - y / 360)
        e = Evidence(
            guard.generation,
            self.window.windowNumber(),
            self.tick_count,
            self.tick_count,
            now,
            guard.target,
            button.isEnabled(),
            box,
        )
        if "失败" in status:
            state = "retry"
        elif "详情" in status:
            state = "detail"
        elif "已加载" in status:
            state = "ready"
        else:
            return
        if self.guide and state == "ready":
            button.setTitle_("目标 · " + guard.target)
            self.report_("guide")
            timer.invalidate()
            return

        def dispatch(evidence):
            self.report_("dispatch_" + evidence.target)
            button.sendAction_to_(button.action(), button.target())

        result = self.task.observe(
            state,
            e,
            now,
            dispatch,
            detail=self.labels[guard.target].stringValue().split()[-1]
            if state == "ready"
            else status.split()[-1],
        )
        self.report_(result)
        if self.stream and guard.stopped.is_set():
            self.stream.change(guard)
        if result == "notify_retry":
            self.status.setStringValue_("检测到重试提示，已暂停")
        if result == "verified":
            self.status.setStringValue_(status + "   ✓ 已验证")
            if self.exit_on_success:
                finish_demo()

    def configure_(self, args):
        self.exit_on_success = args.exit_on_success
        self.guide = args.guide
        self.stream = args.stream
        self.start_(args.seed)
        self.task = QuoteTask(self.window.windowNumber(), getattr(args, "target", "B"))
        self.tick_count = 0
        if self.stream:
            self.stream.change(self.task.guard)
        for x, title, selector, key in [
            (410, "改成 C", "change:", "k"),
            (514, "停止", "stop:", "."),
        ]:
            control = A.NSButton.buttonWithTitle_target_action_(title, self, selector)
            control.setKeyEquivalent_(key)
            control.setFrame_(((x, 300), (96, 36)))
            self.window.contentView().addSubview_(control)
        F.NSTimer.scheduledTimerWithTimeInterval_target_selector_userInfo_repeats_(
            0.05, self, "tick:", None, True
        )


class VisualDemo(Demo):
    """Apply model predictions from the continuous caption stream."""

    def configure_(self, args):
        from visual import VisualTask

        args.stream.visual = True
        super().configure_(args)
        self.visual = VisualTask(self.window, args.guide, task=self.task)

    def tick_(self, timer):
        if self.task.guard.stopped.is_set():
            return
        try:
            self.advance_(timer)
        except Exception as exc:  # noqa: BLE001 - never escape the AppKit timer callback
            self.report_("inference_failed")
            print(exc, file=sys.stderr, flush=True)
            self.stop_(None)
            if self.exit_on_success:
                finish_demo()

    def advance_(self, timer):
        stream = self.stream
        guard = self.task.guard
        event = stream.poll(self.window, guard)
        if event is None:
            return
        result = self.visual.apply(
            event, stream.recent.get(event.frame), stream.scheduler.last
        )
        stream.trace(**result)
        outcome = result["result"]
        if outcome in ("guide", "verified", "wrong_detail", "notify_retry"):
            timer.invalidate()
            if outcome == "guide":
                self.task.change(None)
            stream.change(guard)
            self.window.setTitle_(
                "Helljumper · "
                + {
                    "verified": "详情编号已验证",
                    "guide": "已标出目标",
                    "notify_retry": "检测到重试提示，已暂停",
                    "wrong_detail": "详情编号不符，已停止",
                }[outcome]
            )
            if self.exit_on_success:
                finish_demo()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--seed", type=int, default=0)
    parser.add_argument("--guide", action="store_true")
    intent = parser.add_mutually_exclusive_group()
    intent.add_argument("--target", choices=("B", "C"), default="B")
    intent.add_argument(
        "--instruction",
        help="等报价单加载完成，打开供应商 B 的报价。如果出现重试提示，先告诉我",
    )
    parser.add_argument("--exit-on-success", action="store_true")
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--model", action="store_true")
    group.add_argument("--vision", action="store_true")
    args = parser.parse_args()
    if args.instruction is not None:
        try:
            args.target = instruction_target(args.instruction)
        except ValueError as error:
            parser.error(str(error))
    args.stream = None
    if args.model or args.vision:
        from live import QuoteStream

        args.stream = QuoteStream()
    app = A.NSApplication.sharedApplication()
    app.setActivationPolicy_(A.NSApplicationActivationPolicyRegular)
    demo = (VisualDemo if args.vision else Demo).alloc().init()
    demo.configure_(args)
    try:
        app.run()
    finally:
        if args.stream:
            args.stream.close()
