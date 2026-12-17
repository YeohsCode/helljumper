import platform
import subprocess
import sys
from importlib.metadata import version
from importlib.util import find_spec

from .models.weights import MANIFEST, verify


def diagnostic():
    darwin = sys.platform == "darwin"
    modules = {
        m: find_spec(m) is not None
        for m in (
            "av",
            "Quartz",
            "Vision",
            "CoreMedia",
            "ScreenCaptureKit",
            "ApplicationServices",
            "Foundation",
            "mlx",
            "mlx_vlm",
        )
    }
    permissions = {
        "screen_recording": None,
        "accessibility": None,
        "microphone": "not_requested",
    }
    if darwin and modules["Quartz"]:
        import Quartz

        permissions["screen_recording"] = bool(Quartz.CGPreflightScreenCaptureAccess())
    if darwin and modules["ApplicationServices"]:
        import ctypes

        trusted = ctypes.CDLL(
            "/System/Library/Frameworks/ApplicationServices.framework/ApplicationServices"
        ).AXIsProcessTrusted
        trusted.restype = ctypes.c_bool
        permissions["accessibility"] = bool(trusted())
    weights = {}
    for name, spec in MANIFEST.items():
        try:
            verify(name)
            status = "verified"
        except (OSError, ValueError):
            status = "missing_or_invalid"
        weights[name] = {"revision": spec["revision"], "status": status}
    info = {
        "system": platform.system(),
        "os_version": platform.mac_ver()[0] or platform.release(),
        "arch": platform.machine(),
        "python": platform.python_version(),
        "av": version("av"),
        "permissions": permissions,
        "modules": modules,
        "weights": weights,
    }
    if darwin:

        def sysctl(key):
            return subprocess.check_output(["sysctl", "-n", key], text=True).strip()

        info.update(
            model=sysctl("hw.model"),
            chip=sysctl("machdep.cpu.brand_string"),
            memory_bytes=int(sysctl("hw.memsize")),
        )
    return info
