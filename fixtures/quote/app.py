"""Render the quote window and write its event log to stdout."""

import argparse
import json
import time

import AppKit as A
import Foundation as F

from helljumper.streaming.sources import quote_layout


class Fixture(A.NSObject):
    def start_(self, seed):
        self.delay, self.retry, self.rows = quote_layout(seed)
        self.window = A.NSWindow.alloc().initWithContentRect_styleMask_backing_defer_(
            ((150, 200), (640, 360)),
            A.NSWindowStyleMaskTitled | A.NSWindowStyleMaskClosable,
            A.NSBackingStoreBuffered,
            False,
        )
        self.window.setTitle_("Helljumper · RFQ-248")
        self.window.setReleasedWhenClosed_(False)
        self.window.setDelegate_(self)
        self.buttons = []
        self.labels = {}
        self.status = self.label_y_("供应商报价单     正在加载…", 300)
        for supplier, (x, y) in self.rows.items():
            self.labels[supplier] = self.label_y_(
                f"供应商 {supplier}         RFQ-248-{supplier}", 320 - y
            )
            button = A.NSButton.buttonWithTitle_target_action_("打开", self, "open:")
            button.setFrame_(((x, 320 - y), (88, 40)))
            button.setTag_(ord(supplier))
            button.setEnabled_(False)
            self.window.contentView().addSubview_(button)
            self.buttons.append(button)
        if getattr(self, "manual_clock", False):
            self.record_("loading")
            return
        self.window.makeKeyAndOrderFront_(None)
        self.record_("loading")
        F.NSTimer.scheduledTimerWithTimeInterval_target_selector_userInfo_repeats_(
            self.delay / 1000, self, "ready:", None, False
        )

    def label_y_(self, text, y):
        label = A.NSTextField.labelWithString_(text)
        label.setFont_(A.NSFont.systemFontOfSize_(19))
        label.setFrame_(((36, y), (375, 34)))
        self.window.contentView().addSubview_(label)
        return label
        return label

    def record_(self, state):
        self.window.displayIfNeeded()
        print(
            json.dumps(
                {
                    "window": self.window.windowNumber(),
                    "event": state,
                    "display_call_ns": time.monotonic_ns(),
                    "rows": self.rows,
                }
            ),
            flush=True,
        )

    def ready_(self, timer):
        if self.retry:
            self.status.setStringValue_("加载失败，请重试")
            self.record_("retry")
            if getattr(self, "manual_clock", False):
                return
            alert = A.NSAlert.alloc().init()
            alert.setMessageText_("加载失败")
            alert.addButtonWithTitle_("重试")
            alert.addButtonWithTitle_("取消")

            def answer(code):
                if code == A.NSAlertFirstButtonReturn:
                    self.retry = False
                    self.ready_(None)

            alert.beginSheetModalForWindow_completionHandler_(self.window, answer)
            return
        for button in self.buttons:
            button.setEnabled_(True)
        self.status.setStringValue_("供应商报价单     已加载")
        self.record_("ready")

    def open_(self, sender):
        for button in self.buttons:
            button.setEnabled_(False)
        name = chr(sender.tag())
        self.status.setStringValue_("报价详情     RFQ-248-" + name)
        self.record_("detail_" + name)

    def windowWillClose_(self, notification):
        A.NSApp.terminate_(None)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--seed", type=int, default=0)
    args = parser.parse_args()
    app = A.NSApplication.sharedApplication()
    app.setActivationPolicy_(A.NSApplicationActivationPolicyRegular)
    fixture = Fixture.alloc().init()
    fixture.start_(args.seed)
    app.run()
