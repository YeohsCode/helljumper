"""Replay a timed quote scenario in AppKit."""

import argparse
from types import SimpleNamespace

import AppKit as A
import Foundation as F
from demo import Demo, VisualDemo, finish_demo
from live import QuoteStream


def once(seconds, callback):
    return F.NSTimer.scheduledTimerWithTimeInterval_repeats_block_(
        seconds, False, callback
    )


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("case", choices=("open", "retarget", "stop", "retry", "guide"))
    parser.add_argument("--vision", action="store_true")
    args = parser.parse_args()
    case = args.case
    stream = QuoteStream()
    app = A.NSApplication.sharedApplication()
    app.setActivationPolicy_(A.NSApplicationActivationPolicyRegular)
    demo = (VisualDemo if args.vision else Demo).alloc().init()
    seed = {"open": 0, "retarget": 3, "stop": 2, "retry": 1, "guide": 0}[case]
    try:
        demo.configure_(
            SimpleNamespace(
                seed=seed, stream=stream, guide=case == "guide", exit_on_success=True
            )
        )
        if case == "retarget":
            once(0.7, lambda _: demo.change_(None))
        if case == "stop":
            once(0.7, lambda _: demo.stop_(None))
        # Keep observing after cancellation through the scheduled ready event.
        once(5 if case in ("stop", "retry") else 9, lambda _: finish_demo())
        app.run()
        if case == "guide":
            from pathlib import Path

            from live import pixels

            Path("runs").mkdir(exist_ok=True)
            pixels(demo.window.contentView()).save("runs/guide.png")
        demo.report_("replay_end")
    finally:
        stream.close()


if __name__ == "__main__":
    main()
