"""Boot the pinned x86 guest through local Docker and check the desktop stream."""

import argparse
import base64
import io
import json
import os
import shutil
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

from PIL import Image

if __package__:
    from .display import Display
    from .docker_image import paths, specification
    from .prepare import DEFAULT, RELEASE, digest
else:
    from display import Display
    from docker_image import paths, specification
    from prepare import DEFAULT, RELEASE, digest


# With TCG's "max", LLVM identifies the guest as an older AMD family 6
# processor and GNOME Shell aborts when compiling 64-bit shaders.
CPU_MODEL = "Nehalem-v1"


def docker(*args):
    binary = shutil.which("docker") or str(Path.home() / ".orbstack/bin/docker")
    return subprocess.check_output([binary, *args], text=True, timeout=120).strip()


def local_docker():
    socket = Path.home() / ".orbstack/run/docker.sock"
    if socket.is_socket() and not os.getenv("DOCKER_HOST"):
        os.environ["DOCKER_HOST"] = f"unix://{socket}"
    if not os.getenv("DOCKER_HOST", "unix:///var/run/docker.sock").startswith(
        "unix://"
    ):
        raise ValueError("Use a local Docker socket")
    if os.getenv("DOCKER_CONTEXT"):
        raise ValueError("Unset DOCKER_CONTEXT and use a local Docker socket")
    if not os.getenv("DOCKER_HOST"):
        endpoint = docker(
            "context", "inspect", "--format", "{{.Endpoints.docker.Host}}"
        )
        if not endpoint.startswith("unix://"):
            raise ValueError("Docker context is not local")
        # docker-py does not read the CLI's selected context. Both must use
        # the same verified local socket when the real provider is created.
        os.environ["DOCKER_HOST"] = endpoint


def start(image, disk, ports=(5000,), size="32G"):
    local_docker()
    args = [
        "run",
        "-d",
        "--platform",
        "linux/amd64",
        "--pull=never",
        "--label",
        "helljumper.osworld=2.1",
        "-e",
        "KVM=N",
        "-e",
        f"CPU_MODEL={CPU_MODEL}",
        "-e",
        "NETWORK=user",
        "-e",
        "USER_PORTS=5000,9222,8080",
        "-e",
        "RAM_SIZE=4G",
        "-e",
        "CPU_CORES=4",
        "-e",
        f"DISK_SIZE={size}",
        "--mount",
        f"type=bind,src={disk.resolve(strict=True)},dst=/System.qcow2,readonly",
    ]
    for port in ports:
        args.extend(("-p", f"127.0.0.1::{port}"))
    cid = docker(*args, image)
    try:
        bindings = {}
        for port in ports:
            host, mapped = docker("port", cid, f"{port}/tcp").rsplit(":", 1)
            if host != "127.0.0.1":
                raise RuntimeError("Unexpected public Docker port")
            bindings[port] = int(mapped)
        return cid, bindings
    except BaseException:
        docker("rm", "-fv", cid)
        raise


def check_frame(data):
    with Image.open(io.BytesIO(data)) as image:
        if image.size != (1920, 1080):
            raise ValueError(f"Unexpected size {image.size}")
        image.load()
        # Ignore cursor-sized outliers on a uniform X server background.
        hist = image.convert("L").histogram()
        mode = max(range(256), key=hist.__getitem__)
        total = image.width * image.height
        contrast = total - sum(hist[max(mode - 4, 0) : mode + 5])
        if contrast < total // 200:
            raise ValueError(
                f"Blank or cursor-only screen ({contrast} contrasting pixels)"
            )
        return image.convert("RGB")


def keep_guest_awake(opener, port):
    """Keep the disposable GNOME session visible during setup and inference."""
    for command in (
        ["gsettings", "set", "org.gnome.desktop.session", "idle-delay", "uint32 0"],
        ["xset", "dpms", "force", "on"],
        ["xset", "-dpms"],
        ["xset", "s", "off"],
        [
            "gdbus",
            "call",
            "--session",
            "--dest",
            "org.gnome.ScreenSaver",
            "--object-path",
            "/org/gnome/ScreenSaver",
            "--method",
            "org.gnome.ScreenSaver.SetActive",
            "false",
        ],
    ):
        request = urllib.request.Request(
            f"http://127.0.0.1:{port}/execute",
            data=json.dumps({"command": command, "shell": False}).encode(),
            headers={"Content-Type": "application/json"},
        )
        with opener.open(request, timeout=30) as response:
            if json.load(response).get("returncode") != 0:
                raise ValueError(f"Guest display setup not ready: {command[0]}")


def desktop(cid, port, timeout, *, display=None):
    deadline = time.monotonic() + timeout
    url = f"http://127.0.0.1:{port}/screenshot"
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    last = "not ready"
    awake = False
    while time.monotonic() < deadline:
        if docker("inspect", "-f", "{{.State.Running}}", cid) != "true":
            raise RuntimeError("OSWorld VM exited")
        try:
            if display is not None:
                # A boot splash can also be colorful. Wait for the desktop session.
                payload = {
                    "command": [
                        "systemctl",
                        "--user",
                        "is-active",
                        "org.gnome.Shell@x11.service",
                    ],
                    "shell": False,
                }
                query = urllib.request.Request(
                    f"http://127.0.0.1:{port}/execute",
                    data=json.dumps(payload).encode(),
                    headers={"Content-Type": "application/json"},
                )
                with opener.open(query, timeout=25) as res:
                    state = json.load(res)
                if (
                    state.get("returncode") != 0
                    or state.get("output", "").strip() != "active"
                ):
                    raise ValueError("GNOME Shell not yet active")
                if not awake:
                    keep_guest_awake(opener, port)
                    awake = True
                return check_frame(display.get_screenshot())
            with opener.open(url, timeout=10) as res:
                return check_frame(res.read(16 * 1024**2))
        except (OSError, ValueError, EOFError) as exc:
            if str(exc) != last:
                print(f"Waiting for desktop: {exc}", file=sys.stderr, flush=True)
            last = str(exc)
        time.sleep(5)
    raise TimeoutError(f"Desktop not ready: {last}")


def frames(port, out):
    import inspect

    from websockets.sync.client import connect

    url = f"ws://127.0.0.1:{port}/ws?fps=4&format=png&quality=70"
    options = (
        {"proxy": None} if "proxy" in inspect.signature(connect).parameters else {}
    )
    with connect(
        url, open_timeout=10, close_timeout=3, max_size=24 * 1024**2, **options
    ) as ws:
        if json.loads(ws.recv(timeout=15))["type"] != "session_started":
            raise ValueError("Invalid stream header")
        stamps = []
        for _ in range(16):
            event = json.loads(ws.recv(timeout=15))
            if event["type"] == "frame":
                arrived = time.monotonic()
                data = base64.b64decode(event["data"], validate=True)
                try:
                    check_frame(data)
                except ValueError:
                    stamps.clear()
                    continue
                stamps.append(arrived)
                if len(stamps) == 4:
                    (out / "stream.png").write_bytes(data)
                    return [round((t - stamps[0]) * 1000) for t in stamps]
    raise ValueError("Fewer than four decoded desktop frames")


def configure_mac_provider(env_module, image, *, use_display=False):
    """Use the same local container settings for DesktopEnv and standalone boot."""
    from desktop_env.providers.docker.manager import DockerVMManager
    from desktop_env.providers.docker.provider import DockerProvider

    local_docker()
    factory = env_module.create_vm_manager_and_provider

    class MacDockerProvider(DockerProvider):
        def assert_alive(self):
            state = json.loads(
                docker("inspect", "--format", "{{json .State}}", self.container)
            )
            if not state["Running"]:
                raise RuntimeError(
                    f"Docker guest exited; stopping setup retries: {state}"
                )

        def start_emulator(self, path_to_vm, headless, os_type):
            if os_type.lower() != "ubuntu":
                raise ValueError("This runtime expects the Ubuntu 2.1 image")
            cid, ports = start(
                image,
                Path(path_to_vm),
                (5000, 8006, 9222, 8080),
                self.environment["DISK_SIZE"],
            )
            self.container = cid
            self.server_port = ports[5000]
            self.vnc_port = ports[8006]
            self.chromium_port = ports[9222]
            self.vlc_port = ports[8080]
            try:
                self.display = Display(cid) if use_display else None
                desktop(cid, self.server_port, 1800, display=self.display)
            except BaseException:
                self.stop_emulator(path_to_vm)
                raise

        def get_ip_address(self, path_to_vm):
            return f"127.0.0.1:{self.server_port}:{self.chromium_port}:{self.vnc_port}:{self.vlc_port}"

        def stop_emulator(self, path_to_vm, region=None, *args, **kwargs):
            if self.container:
                docker("rm", "-fv", self.container)
                self.container = None

    def make(provider_name, region=None, **kwargs):
        if provider_name == "docker":
            return DockerVMManager(), MacDockerProvider(region)
        return factory(provider_name, region, **kwargs)

    env_module.create_vm_manager_and_provider = make


def display_frames(display, out):
    stamps = []
    next_frame = time.monotonic()
    for _ in range(4):
        time.sleep(max(0, next_frame - time.monotonic()))
        next_frame = time.monotonic() + 0.25
        data = display.get_screenshot()
        stamps.append(time.monotonic())
        check_frame(data)
    (out / "stream.png").write_bytes(data)
    return [round((t - stamps[0]) * 1000) for t in stamps]


def run(root, out, timeout, capture="websocket"):
    spec = specification(root)
    archive, disk, _ = paths(root, spec)
    if (
        digest(archive) != spec["artifact_sha256"].removeprefix("sha256:")
        or digest(disk) != disk.with_suffix(".sha256").read_text().strip()
    ):
        raise ValueError("Failed disk integrity check")
    out.mkdir(parents=True, exist_ok=False)
    report = {
        "release": RELEASE,
        "image": spec["runtime_image"],
        "platform": "linux/amd64",
        "acceleration": "tcg",
        "cpu_model": CPU_MODEL,
        "capture": capture,
        "status": "starting",
    }

    def save():
        (out / "report.tmp").write_text(json.dumps(report, indent=2) + "\n")
        (out / "report.tmp").replace(out / "report.json")

    save()
    cid = None
    start_at = time.monotonic()
    try:
        cid, ports = start(spec["runtime_image"], disk)
        port = ports[5000]
        print("OSWorld started", cid[:12], "localhost", port, flush=True)
        display = Display(cid) if capture == "display" else None
        image = desktop(cid, port, timeout, display=display)
        report.update(
            status="screenshot",
            size=image.size,
            boot_s=round(time.monotonic() - start_at, 2),
        )
        image.save(out / "desktop.png")
        save()
        arrivals = display_frames(display, out) if display else frames(port, out)
        report.update(frame_arrivals_ms=arrivals, status="stream_ready")
    except BaseException as exc:
        report.update(status="failed", error=str(exc))
        raise
    finally:
        save()
        print(report, flush=True)
        if cid:
            try:
                with (out / "boot.log").open("w") as log:
                    subprocess.run(
                        [
                            shutil.which("docker")
                            or str(Path.home() / ".orbstack/bin/docker"),
                            "logs",
                            "--tail",
                            "100",
                            cid,
                        ],
                        stdout=log,
                        stderr=subprocess.STDOUT,
                        timeout=20,
                        check=False,
                    )
            finally:
                docker("rm", "-fv", cid)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=DEFAULT)
    parser.add_argument("--timeout", type=int, default=1800)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument(
        "--capture", choices=("websocket", "display"), default="websocket"
    )
    args = parser.parse_args()
    run(args.root.resolve(), args.out, args.timeout, args.capture)
