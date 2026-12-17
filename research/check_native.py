"""Locate and press a checkbox in an isolated Chromium window."""

import json
import subprocess
import sys
from pathlib import Path

from playwright.sync_api import sync_playwright

from helljumper.platforms.macos.desktop import windows


def invoke(number, *options):
    cmd = [
        sys.executable,
        "-c",
        "from helljumper.cli import main;raise SystemExit(main())",
        "locate",
        "--window",
        str(number),
        "--label",
        "Pretty-print",
        *options,
    ]
    response = subprocess.run(
        cmd, capture_output=True, text=True, timeout=25, check=False
    )
    if not response.stdout:
        raise RuntimeError(response.stderr)
    result = json.loads(response.stdout)
    print(json.dumps(result), flush=True)
    return result


def main():
    before = {w.number for w, _ in windows()}
    report = Path("benchmarks/streaming/summary.json").resolve(strict=True)
    with sync_playwright() as pw:
        browser = pw.chromium.launch(
            headless=False, args=["--disable-gpu", "--force-renderer-accessibility"]
        )
        try:
            page = browser.new_page(offline=True)
            page.goto(report.as_uri())
            page.wait_for_timeout(800)
            fresh = [
                w
                for w, n in windows()
                if w.number not in before and "chrom" in n.lower()
            ]
            if len(fresh) != 1:
                raise RuntimeError("No unique new Chromium window")
            window = fresh[0].number
            ocr = invoke(window, "--source", "ocr")
            found = invoke(window, "--role", "AXCheckBox")
            if found["status"] != "located" or page.url != report.as_uri():
                raise RuntimeError("Unexpected native window or control")
            pressed = invoke(window, "--role", "AXCheckBox", "--press")
            if not pressed.get("verified_change") or ocr["status"] != "located":
                raise RuntimeError("Check the recorded observation and toggle")
        finally:
            browser.close()


if __name__ == "__main__":
    main()
