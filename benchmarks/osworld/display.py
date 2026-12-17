"""Capture the local VM display outside the emulated Ubuntu screenshot server."""

import io
import shutil
import subprocess
import threading
from pathlib import Path

from PIL import Image

# The pinned container exposes the QEMU monitor on its loopback interface.
# Read each prompt before proceeding. Keep the temporary PPM in shared memory.
# No model output, task content or guest text enters the monitor command.
_CAPTURE = r"""
set -e
file=$(mktemp /dev/shm/helljumper-XXXXXXXX.ppm)
trap 'rm -f "$file"' EXIT
exec 4<>/dev/tcp/127.0.0.1/7100
read -r -t 3 -d ')' greeting <&4
printf 'screendump %s\n' "$file" >&4
read -r -t 5 -d ')' confirmation <&4
cat "$file"
"""


class Display:
    def __init__(self, cid):
        self.cid = cid
        self.lock = threading.Lock()
        self.binary = shutil.which("docker") or str(Path.home() / ".orbstack/bin/docker")

    def get_screenshot(self):
        with self.lock:
            raw = subprocess.check_output(
                [self.binary, "exec", self.cid, "bash", "-c", _CAPTURE], timeout=10
            )
        with Image.open(io.BytesIO(raw), formats=["PPM"]) as frame:
            if frame.size != (1920, 1080):
                raise ValueError(f"Unexpected size {frame.size}")
            output = io.BytesIO()
            frame.save(output, format="PNG", compress_level=1)
            return output.getvalue()
