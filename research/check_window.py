"""Opt-in macOS smoke test, scoped to a new fixture window."""

import json
import subprocess
import sys
from pathlib import Path


def main():
    fixture = Path(__file__).resolve().parents[1] / "fixtures/quote/app.py"
    proc = subprocess.Popen(
        [sys.executable, str(fixture), "--seed", "6"], stdout=subprocess.PIPE, text=True
    )
    try:
        first = json.loads(proc.stdout.readline())
        result = subprocess.run(
            [
                str(Path(sys.executable).with_name("helljumper")),
                "watch",
                "--window",
                str(first["window"]),
                "--seconds",
                "4",
            ],
            capture_output=True,
            text=True,
            timeout=30,
            check=True,
        )
        records = [json.loads(line) for line in result.stdout.splitlines()]
        summary = records[-1]
        assert summary["source"] == "live" and summary["updates"] >= 10, summary
        assert all(e["window"] == first["window"] for e in records[:-1])
        print(json.dumps(summary))
    finally:
        proc.terminate()
        proc.wait(timeout=5)


if __name__ == "__main__":
    main()
