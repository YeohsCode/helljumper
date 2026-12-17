"""Exercise window input on a local results page in Chromium."""

import json
import subprocess
import sys
from pathlib import Path

from playwright.sync_api import sync_playwright

from helljumper.platforms.macos.desktop import attr, root_for, windows


def send(window, *options, text=""):
    cmd = [
        sys.executable,
        "-c",
        "from helljumper.cli import main;raise SystemExit(main())",
        "input",
        "--window",
        str(window.number),
        *options,
    ]
    p = subprocess.run(
        cmd, input=text, text=True, capture_output=True, timeout=12, check=False
    )
    if p.returncode:
        raise RuntimeError(p.stderr)
    print(p.stdout, end="", flush=True)


def main():
    existing = {w.number for w, _ in windows()}
    file = Path("benchmarks/streaming/summary.json").resolve(strict=True)
    with sync_playwright() as pw:
        browser = pw.chromium.launch(
            headless=False, args=["--disable-gpu", "--force-renderer-accessibility"]
        )
        try:
            page = browser.new_page(offline=True)
            page.goto(file.as_uri())
            page.wait_for_timeout(800)
            new = [
                w
                for w, n in windows()
                if w.number not in existing and "chrom" in n.lower()
            ]
            if len(new) != 1 or page.url != file.as_uri():
                raise RuntimeError("Expected one new local browser window")
            window = new[0]
            app, root = root_for(window)
            if not attr(app, "AXFrontmost") or attr(app, "AXFocusedWindow") != root:
                raise RuntimeError("Fixture lost focus")
            send(window, "--focus")
            send(window, "--shortcut", "find")
            page.wait_for_timeout(300)
            field = attr(app, "AXFocusedUIElement")
            if field is None or attr(field, "AXRole") != "AXTextField":
                raise RuntimeError("Find did not focus a text field")
            print(
                json.dumps(
                    {
                        "event": "find_focused",
                        "same_window": attr(field, "AXWindow") == root,
                    }
                ),
                flush=True,
            )
            send(window, "--shortcut", "escape")
            page.wait_for_timeout(200)
            send(window, "--focus-document")
            before = page.screenshot()
            send(window, "--scroll", "down")
            page.wait_for_timeout(350)
            if page.screenshot() == before:
                raise RuntimeError("No visible response to Page Down")
            else:
                print(json.dumps({"event": "scroll_pixels_changed"}), flush=True)
            send(window, "--shortcut", "location")
            page.wait_for_timeout(150)
            field = attr(app, "AXFocusedUIElement")
            if not field or attr(field, "AXWindow") != root:
                raise RuntimeError("Address bar not in selected window")
            query = "about:blank"
            send(window, "--text-stdin", text=query)
            page.wait_for_timeout(250)
            if attr(field, "AXValue") != query:
                raise RuntimeError("Address field did not reflect inserted text")
            print(json.dumps({"event": "address_text_verified"}), flush=True)
            send(window, "--shortcut", "escape")
        finally:
            browser.close()


if __name__ == "__main__":
    main()
