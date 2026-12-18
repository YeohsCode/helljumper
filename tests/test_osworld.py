import asyncio
import io
import json
from types import SimpleNamespace

import pytest
from PIL import Image, ImageDraw

from benchmarks.osworld import agent, compare, docker_boot, host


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


@pytest.mark.parametrize("model", ["efficientstream-mlx", "minicpm-o-4_5-mlx-4bit"])
def test_slow_stream_keeps_unpaired_frame(monkeypatch, model):
    from unittest.mock import AsyncMock

    from helljumper.streaming.backend import Backend

    async def run():
        chunks = asyncio.Queue()
        reader = asyncio.StreamReader()
        writer = SimpleNamespace(write=lambda data: None, drain=AsyncMock())
        data = png((100, 100, 500, 500))

        def push(n, ms):
            msg = {"kind": "frame", "frame": n, "ms": ms, "bytes": len(data)}
            reader.feed_data(json.dumps(msg).encode() + b"\n" + data)

        async def events():
            await asyncio.Future()
            yield

        backend = SimpleNamespace(
            name=model,
            scheduler=Backend(model).scheduler,
            append=chunks.put,
            events=events,
            instruct=AsyncMock(),
            cancel=AsyncMock(),
            drain=AsyncMock(),
        )
        begin = {"generation": 1, "instruction": "Observe"}
        log = io.StringIO()
        task = asyncio.create_task(agent.episode(reader, writer, backend, begin, log))
        push(1, 0)
        single = await asyncio.wait_for(chunks.get(), 1)
        mini = model == "minicpm-o-4_5-mlx-4bit"
        assert single.complete == mini and [f.frame for f in single.frames] == [1]
        push(2, 2000)
        push(3, 2250)
        pair = await asyncio.wait_for(chunks.get(), 1)
        assert pair.complete and [f.frame for f in pair.frames] == (
            [2] if mini else [2, 3]
        )
        if mini:
            push(4, 3000)
            sample = await asyncio.wait_for(chunks.get(), 1)
            assert [f.frame for f in sample.frames] == [4] and not sample.reset
        assert pair.reset == "missing_samples"
        reader.feed_data(b'{"kind":"stop"}\n')
        await asyncio.wait_for(task, 1)
        if mini:
            assert json.loads(log.getvalue())["unsampled_frames"] == 1

    monkeypatch.setattr(agent, "PAIR_WAIT_S", 0.01)
    asyncio.run(run())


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


@pytest.mark.parametrize("native", [False, True])
def test_dynamic_guest_loop(monkeypatch, native):
    async def episode():
        reader = asyncio.StreamReader()
        loop = asyncio.get_running_loop()
        seen = []
        frames = iter([png((i, 0, i + 2, 3)) for i in range(12)])
        commands = iter(["CLICK 25.5 127", "SCROLL DOWN", "DONE"])

        def step(action, pause):
            seen.append(action)
            return None, 0, action == "DONE", {}

        env = SimpleNamespace(
            instruction="demo",
            controller=SimpleNamespace(get_screenshot=lambda: next(frames)),
            step=step,
        )

        class Pipe:
            def write(self, payload):
                header = json.loads(payload.split(b"\n", 1)[0])
                if header["kind"] == "begin":
                    msg = {"ready": True}
                elif header["kind"] == "stop":
                    msg = {"stopped": True}
                else:
                    command = next(commands, None)
                    if command is None:
                        return
                    msg = {
                        "generation": 1,
                        "frame": header["frame"],
                        "proposal": command,
                    }
                loop.call_soon_threadsafe(
                    reader.feed_data, json.dumps(msg).encode() + b"\n"
                )

            def flush(self):
                pass

        def recv_event(timeout):
            import time

            time.sleep(0.05)
            return {"type": "frame", "data": next(frames)}

        stream = SimpleNamespace(recv_event=recv_event) if native else None
        trace = io.StringIO()
        row = await host.play(
            env, reader, Pipe(), 1, {"steps": 4, "seconds": 5}, trace, stream
        )
        assert row["termination"] == "done" and seen == [
            {"action_type": "SCROLL", "dy": -3},
            "DONE",
        ]
        rejected = json.loads(trace.getvalue().splitlines()[0])
        assert rejected["rejected"] == "invalid_action"
        assert rejected["error"] == "coordinate_syntax"
        assert "25.5" not in trace.getvalue()

    monkeypatch.setattr(host, "FPS", 10)
    asyncio.run(episode())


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


def test_review_pairs_observer_and_planner_images_without_logging_text(tmp_path):
    from helljumper.harness.control import Control, Snapshot
    from helljumper.harness.decision import Config, Decision

    review = agent.Review(tmp_path / "review")
    rows = []
    source = png((10, 20, 210, 110))
    target = png((60, 150, 525, 458))
    review.capture(SimpleNamespace(frame=12, pts_ms=3000), source)
    review.capture(SimpleNamespace(frame=13, pts_ms=3250), target)

    async def decide(image, context):
        # Capture continues during a slow planner call. The source frame can expire.
        review.frames.clear()
        c.update(Snapshot(46, 11500, Image.new("RGB", host.SIZE), b"reply frame"))
        return Decision("CLICK", "327 515", "private evidence")

    c = Control(
        SimpleNamespace(config=Config(), decide=decide),
        "private goal",
        rows.append,
        review=review,
    )
    c.observe(
        SimpleNamespace(
            frame=12,
            pts_ms=3000,
            metrics={},
            raw="private observation",
            event="Observe",
        )
    )
    snapshot = Snapshot(13, 3250, Image.open(io.BytesIO(target)).convert("RGB"), target)
    c.update(snapshot)
    asyncio.run(c.ask(snapshot))
    assert (review.folder / "001.png").read_bytes() == target
    assert (review.folder / "001-source-0.png").read_bytes() == source
    details = json.loads((review.folder / "001.json").read_text())
    assert details["observations"][0]["frame"] == 12
    assert details["evidence"] == "private evidence"
    assert details["reply_frame"] == 46 and details["point_1000"] == [327, 515]
    assert (review.folder / "001-reply.png").read_bytes() == b"reply frame"
    assert "point_1000" not in rows[0]
    assert "private goal" not in json.dumps(details)
    assert rows[0]["observation_sources"] == [{"source": "spontaneous", "age_ms": 250}]
    assert "private" not in json.dumps(rows)
