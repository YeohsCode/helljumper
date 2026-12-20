"""Real Ubuntu guest on macOS QEMU, using the release-pinned disk and firmware.

This is a separately identified provider, not the reference Docker runtime.
"""

import io
import json
import shutil
import socket
import subprocess
import tempfile
import threading
import time
import urllib.request
from pathlib import Path

from PIL import Image

from .docker_boot import CPU_MODEL, check_frame, keep_guest_awake
from .prepare import digest

QEMU_VERSION = "11.1.4"
FIRMWARE_SHA256 = "cf2da719c3c64b94b6effc9a7c1188b6d635f319af9db12b1b2e669952c9a8c2"
FIRMWARE = Path(__file__).resolve().parents[2] / ".local/osworld/native/OVMF.fd"


def free_port():
    with socket.socket() as server:
        server.bind(("127.0.0.1", 0))
        return server.getsockname()[1]


class NativeVM:
    def __init__(self, disk, out):
        self.disk, self.out = Path(disk).resolve(), Path(out).resolve()
        self.out.mkdir(parents=True, exist_ok=True)
        self.process = self.temp = self.monitor = self.log = None
        self.lock = threading.Lock()

    def start(self):
        binary, image_tool = (
            shutil.which("qemu-system-x86_64"),
            shutil.which("qemu-img"),
        )
        if not binary or not image_tool:
            raise RuntimeError("Native QEMU is unavailable")
        version = subprocess.check_output(
            [binary, "--version"], text=True
        ).splitlines()[0]
        if QEMU_VERSION not in version:
            raise RuntimeError(f"Expected QEMU {QEMU_VERSION}, got {version}")
        if digest(FIRMWARE) != FIRMWARE_SHA256:
            raise ValueError("Firmware differs from the pinned Docker image's OVMF.fd")
        if digest(self.disk) != self.disk.with_suffix(".sha256").read_text().strip():
            raise ValueError("Release guest disk changed")
        self.temp = tempfile.TemporaryDirectory(prefix="hj-qemu-")
        folder = Path(self.temp.name)
        self.monitor_path = folder / "monitor.sock"
        overlay, firmware = folder / "boot.qcow2", folder / "OVMF.fd"
        shutil.copyfile(FIRMWARE, firmware)
        subprocess.run(
            [
                image_tool,
                "create",
                "-f",
                "qcow2",
                "-F",
                "qcow2",
                "-b",
                str(self.disk),
                str(overlay),
            ],
            check=True,
            capture_output=True,
        )
        ports = [free_port() for _ in range(5)]
        if len(set(ports)) != len(ports):
            raise RuntimeError("Temporary port allocation collision")
        (
            self.server_port,
            self.chromium_port,
            self.vlc_port,
            self.ssh_port,
            self.vnc_port,
        ) = ports
        network = (
            "user,id=hostnet0,host=20.20.20.1,net=20.20.20.0/24,dhcpstart=20.20.20.21"
        )
        for host, guest in zip(ports[:4], (5000, 9222, 8080, 22), strict=True):
            network += f",hostfwd=tcp:127.0.0.1:{host}-20.20.20.21:{guest}"
        args = [
            binary,
            "-cpu",
            CPU_MODEL + ",l3-cache=on,+hypervisor,+ssse3,+sse4.1,+sse4.2",
            "-smp",
            "4,sockets=1,cores=4,threads=1",
            "-m",
            "4096",
            "-machine",
            "q35,smm=off,vmport=off,hpet=off",
            "-accel",
            "tcg,thread=multi",
            "-display",
            "none",
            "-vnc",
            f"127.0.0.1:{self.vnc_port - 5900}",
            "-vga",
            "virtio",
            "-monitor",
            f"unix:{self.monitor_path},server=on,wait=off",
            "-serial",
            f"file:{self.out / 'serial.log'}",
            "-device",
            "qemu-xhci,id=xhci",
            "-device",
            "usb-tablet",
            "-netdev",
            network,
            "-device",
            "virtio-net-pci,romfile=,netdev=hostnet0,mac=02:C0:87:5A:DD:85",
            "-hda",
            str(overlay),
            "-drive",
            f"if=pflash,format=raw,file={firmware}",
            "-object",
            "rng-random,id=objrng0,filename=/dev/urandom",
            "-device",
            "virtio-rng-pci,rng=objrng0",
            "-device",
            "virtio-balloon-pci",
        ]
        self.identity = {
            "provider": "mac-native-qemu-tcg",
            "qemu": version,
            "binary_sha256": digest(Path(binary).resolve()),
            "firmware_sha256": FIRMWARE_SHA256,
            "guest_ram_mib": 4096,
            "guest_cpus": 4,
            "cpu_model": CPU_MODEL,
            "argv": args,
        }
        (self.out / "native-runtime.json").write_text(
            json.dumps(self.identity, indent=2) + "\n"
        )
        self.log = (self.out / "qemu.log").open("wb")
        self.process = subprocess.Popen(args, stdout=self.log, stderr=subprocess.STDOUT)
        deadline = time.monotonic() + 20
        while not self.monitor_path.exists():
            if self.process.poll() is not None or time.monotonic() >= deadline:
                raise RuntimeError(
                    "Native QEMU did not create its monitor; inspect qemu.log"
                )
            time.sleep(0.1)
        self.monitor = socket.socket(socket.AF_UNIX)
        self.monitor.settimeout(10)
        self.monitor.connect(str(self.monitor_path))
        self._prompt()

    def _prompt(self):
        data = bytearray()
        while b"(qemu)" not in data:
            part = self.monitor.recv(65536)
            if not part:
                raise EOFError("Native QEMU monitor closed")
            data.extend(part)
            if len(data) > 1024**2:
                raise ValueError("Unexpected monitor response")
        return data

    def get_screenshot(self):
        with self.lock:
            image_path = Path(self.temp.name) / "screen.ppm"
            image_path.unlink(missing_ok=True)
            self.monitor.sendall(f"screendump {image_path}\n".encode())
            response = self._prompt()
            if b"Error" in response:
                raise RuntimeError("Native screenshot command failed")
            with Image.open(image_path, formats=["PPM"]) as image:
                output = io.BytesIO()
                image.save(output, format="PNG", compress_level=1)
                return output.getvalue()

    def wait_desktop(self, timeout=600):
        deadline = time.monotonic() + timeout
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        last = "not ready"
        while time.monotonic() < deadline:
            if self.process.poll() is not None:
                raise RuntimeError("Native QEMU exited; inspect qemu.log")
            try:
                request = urllib.request.Request(
                    f"http://127.0.0.1:{self.server_port}/execute",
                    data=json.dumps(
                        {
                            "command": [
                                "systemctl",
                                "--user",
                                "is-active",
                                "org.gnome.Shell@x11.service",
                            ],
                            "shell": False,
                        }
                    ).encode(),
                    headers={"Content-Type": "application/json"},
                )
                with opener.open(request, timeout=15) as result:
                    status = json.load(result)
                if (
                    status.get("returncode") != 0
                    or status.get("output", "").strip() != "active"
                ):
                    raise ValueError("GNOME Shell not active")
                keep_guest_awake(opener, self.server_port)
                return check_frame(self.get_screenshot())
            except (OSError, ValueError, EOFError) as error:
                last = str(error)
            time.sleep(2)
        raise TimeoutError(f"Native desktop unavailable: {last}")

    def close(self):
        if self.monitor:
            self.monitor.close()
        if self.process and self.process.poll() is None:
            self.process.terminate()
            try:
                self.process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                self.process.kill()
                self.process.wait()
        if self.log:
            self.log.close()
        if self.temp:
            self.temp.cleanup()


def configure_native_provider(env_module, out):
    """Supply a real local provider through upstream's Docker lifecycle contract.

    Upstream only accepts a fixed provider-name set; the selected runtime is
    recorded separately and never represented as the reference Docker image.
    """
    from desktop_env.providers.base import Provider
    from desktop_env.providers.docker.manager import DockerVMManager

    factory = env_module.create_vm_manager_and_provider

    class MacQEMUProvider(Provider):
        display = None

        def prepare_volume(self, path_to_vm, volume_size, os_type):
            if volume_size is not None:
                raise NotImplementedError("Native provider does not resize volumes")

        def start_emulator(self, path_to_vm, headless, os_type):
            if os_type.lower() != "ubuntu":
                raise ValueError("Native provider requires the pinned Ubuntu disk")
            self.display = NativeVM(path_to_vm, out)
            try:
                self.display.start()
                self.display.wait_desktop().save(Path(out) / "desktop.png")
            except BaseException:
                self.display.close()
                raise

        def assert_alive(self):
            if not self.display or self.display.process.poll() is not None:
                raise RuntimeError("Native QEMU guest exited; stopping setup retries")

        def get_ip_address(self, path_to_vm):
            vm = self.display
            self.assert_alive()
            return f"127.0.0.1:{vm.server_port}:{vm.chromium_port}:{vm.vnc_port}:{vm.vlc_port}"

        def save_state(self, path_to_vm, snapshot_name):
            raise NotImplementedError("Native provider does not save snapshots")

        def revert_to_snapshot(self, path_to_vm, snapshot_name):
            # The next start creates a fresh overlay of the immutable base disk.
            self.stop_emulator(path_to_vm)

        def stop_emulator(self, path_to_vm, region=None):
            if self.display:
                self.display.close()

    def make(provider_name, region=None, **kwargs):
        if provider_name == "docker":
            return DockerVMManager(), MacQEMUProvider(region)
        return factory(provider_name, region, **kwargs)

    env_module.create_vm_manager_and_provider = make


if __name__ == "__main__":
    import argparse

    from .docker_image import paths, specification
    from .prepare import DEFAULT

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    if args.out.exists():
        raise FileExistsError(args.out)
    _, disk, _ = paths(DEFAULT, specification(DEFAULT))
    vm = NativeVM(disk, args.out)
    report = {
        "status": "starting",
        "scope": "actual native QEMU desktop boot; no model or task acceptance",
    }
    began = time.monotonic()
    try:
        vm.start()
        vm.wait_desktop().save(vm.out / "desktop.png")
        report.update(status="desktop_ready", boot_s=round(time.monotonic() - began, 3))
    except Exception as error:  # noqa: BLE001 - retain real boot failures
        report.update(status="failed", error=f"{type(error).__name__}: {error}")
    finally:
        vm.close()
        (vm.out / "report.json").write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps(report))
    raise SystemExit(0 if report["status"] == "desktop_ready" else 2)
