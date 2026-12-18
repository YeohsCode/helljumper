import io

import pytest
from PIL import Image, ImageDraw

from benchmarks.osworld import compare, docker_boot, host


def png(rect):
    image = Image.new("RGB", host.SIZE, "white")
    ImageDraw.Draw(image).rectangle(rect, fill="black")
    buf = io.BytesIO()
    image.save(buf, format="PNG")
    return buf.getvalue()


def test_boot_rejects_cursor_only_frame():
    with pytest.raises(ValueError, match="cursor-only"):
        docker_boot.check_frame(png((1728, 972, 1737, 977)))
    assert docker_boot.check_frame(png((100, 100, 500, 500))).size == host.SIZE


def test_dynamic_desktop():
    before = png((0, 0, 2, 2))
    clock = png((1800, 0, 1919, 20))
    for cmd in (
        "DONE",
        "SCROLL DOWN",
        "CLICK 500 500",
        "RIGHT_CLICK 500 500",
        "DOUBLE_CLICK 500 500",
        "DRAG 500 500 100 100",
    ):
        assert host.unchanged(host.action(cmd), before, clock)
    changed = png((940, 530, 980, 550))
    assert not host.unchanged(host.action("CLICK 500 500"), before, changed)
    assert not host.unchanged(host.action("DRAG 0 0 500 500"), before, changed)


def test_guest_action_schema():
    assert host.action("HOTKEY ctrl+shift+s") == {
        "action_type": "HOTKEY",
        "keys": ["ctrl", "shift", "s"],
    }
    assert host.action("TYPE hi there")["text"] == "hi there"
    assert host.action("PRESS enter")["key"] == "enter"
    assert host.steps_for(host.action("DRAG 0 0 1000 1000")) == [
        {"action_type": "MOVE_TO", "x": 0, "y": 0},
        {"action_type": "DRAG_TO", "x": 1919, "y": 1079},
    ]
    for text in (
        "EXECUTE foo",
        "PRESS foo",
        "TYPE a\nb",
        "DRAG 1001 0 0 0",
        "HOTKEY ctrl+ctrl+x",
        "DOUBLE_CLICK -1 1",
        "CLICK 1 1\nDONE",
    ):
        assert host.action(text) is None


def test_pair_different_clients_keep_guest_conditions():
    def run(label, interface):
        return label, {
            "033": {
                "snapshot": "same",
                "instruction_sha256": "same",
                "budget": 5,
                "elapsed_s": 1,
                "status": "evaluated",
                "completed": True,
                "permissions": ["click"],
                "environment": {"size": [1920, 1080], "interface": interface},
            }
        }

    a, b = run("A", "direct"), run("B", "mac-window-1280x720")
    report = compare.compare(["033"], a, b)
    assert report["different_interfaces"]["033"] == ["direct", "mac-window-1280x720"]
    b[1]["033"]["environment"]["size"] = [640, 360]
    with pytest.raises(ValueError, match="environment"):
        compare.compare(["033"], a, b)


def test_macos_review_reads_verified_source_without_execution(tmp_path):
    import hashlib

    from benchmarks.osworld.macos import inspect_task

    path = tmp_path / "task.py"
    content = b'raise RuntimeError("must never execute")\ndef setup(controller):\n    controller.launch("/usr/bin/example")\n'
    sha = hashlib.sha256(content).hexdigest()
    assert inspect_task(path, sha)["status"] == "missing_task"
    path.write_bytes(content)
    assert inspect_task(path, sha) == {
        "status": "needs_native_review",
        "methods": ["setup"],
        "controller_calls": ["launch"],
        "indicators": ["linux_paths"],
    }
    path.write_bytes(b"unverified / invalid Python!")
    assert inspect_task(path, sha)["status"] == "hash_mismatch"
