import asyncio
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock

from PIL import Image

from helljumper.contracts import Frame, UserCommand, VideoChunk
from helljumper.harness.control import Control, Snapshot
from helljumper.harness.decision import Config, Decision
from helljumper.streaming.backend import Backend


def test_model_override_and_silent_stream(tmp_path):
    path = tmp_path / "config.toml"
    path.write_text('[decision]\nmodel = "custom-vision"\nmax_calls = 5\n')
    config = Config.read(path, model=None)
    assert config.model == "custom-vision"
    assert config.observer == "minicpm-o-4_5-mlx-4bit"
    assert Backend(config.observer).bits == 4
    assert (
        Config.read(path, observer="efficientstream-mlx").observer
        == "efficientstream-mlx"
    )
    config = Config.read(path, model="gpt-6.1-terra")
    assert config.model == "gpt-6.1-terra" and config.max_calls == 5
    decide = AsyncMock(return_value=Decision("WAIT", "", ""))
    c = Control(SimpleNamespace(config=config, decide=decide), "task", lambda _: None)
    for n, kind, metrics in [
        (1, "Observe", {}),
        (2, "gap", {"dropped": 2}),
        (3, "Silence", {"page_refresh": True}),
    ]:
        c.observe(
            SimpleNamespace(
                frame=n, pts_ms=n * 250, event=kind, metrics=metrics, raw="old"
            )
        )
    frame = Snapshot(4, 1000, Image.new("RGB", (1, 1)), b"png")
    asyncio.run(c.ask(frame))
    context = decide.call_args.args[1]
    assert context["observations"] == []
    assert context["stream"] == {
        "frame": 3,
        "event": "Silence",
        "lag_ms": 250,
        "last_refresh_ms": 750,
        "dropped_since_plan": 2,
    }
    asyncio.run(c.ask(frame, verify=True))
    assert "stream" not in decide.call_args.args[1]


def test_planner_rechecks_and_waits_for_action_ack():
    async def run():
        click = Decision("CLICK", "300 400", "button")
        done = Decision("DONE", "", "proof")
        wait = Decision("WAIT", "", "loading")
        replies = iter((click, click, click, done, wait, done, done))
        sent, records, contexts = [], [], []
        image = Image.new("RGB", (200, 200))

        def push(n, ack=0, status=""):
            c.update(Snapshot(n, n * 250, image.copy(), str(n).encode(), ack, status))

        async def decide(png, context):
            contexts.append(context)
            n = int(png)
            if n == 1:
                image.putpixel((60, 80), (255, 255, 255))
                image.paste("white", (50, 50, 90, 100))
            push(n + 1)
            return next(replies)

        async def send(frame, cmd):
            sent.append(cmd)
            if cmd == "CLICK 300 400":
                push(frame.number + 1)
                await asyncio.sleep(0)
            push(
                frame.number + 2, frame.number, "executed" if cmd != "WAIT" else "wait"
            )

        c = Control(
            SimpleNamespace(config=Config(interval_s=0, max_calls=7), decide=decide),
            "task",
            records.append,
        )
        c.observe(
            SimpleNamespace(
                event="Observe", metrics={}, frame=1, pts_ms=100, raw="untrusted"
            )
        )
        push(1)
        await asyncio.wait_for(c.run(send), 1)
        assert sent == ["WAIT", "CLICK 300 400", "WAIT", "WAIT", "DONE"]
        assert [r["reason"] for r in records if r["event"] == "blocked"] == [
            "scene_changed",
            "repeat_on_unchanged_screen",
            "unconfirmed",
        ]
        assert contexts[0]["observations"]
        assert contexts[2]["actions"][-1]["status"] == "executed"
        assert contexts[-1]["mode"] == "verify" and "actions" not in contexts[-1]
        assert "untrusted" not in json.dumps(records)

    asyncio.run(run())


def test_interrupt_cancels_pending_decision():
    async def run():
        started = asyncio.Event()

        async def decide(*_):
            started.set()
            await asyncio.Future()

        send = AsyncMock()
        c = Control(
            SimpleNamespace(config=Config(mode="planner"), decide=decide),
            "go",
            lambda _: None,
        )
        c.update(Snapshot(1, 0, Image.new("RGB", (1, 1)), b""))
        task = asyncio.create_task(c.run(send))
        await started.wait()
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
        send.assert_not_awaited()

    asyncio.run(run())


def test_short_queue_gap_preserves_context_without_crossing_windows():
    b = Backend("mock", bridge_ms=1500)
    b.engine = SimpleNamespace(
        update=lambda *_: ("Silence", "", {}), reset=lambda: None
    )

    def submit(n, ms, window):
        f = Frame(n, ms, Image.new("RGB", (8, 8)), window=window)
        chunk = VideoChunk(ms, ms + 1, (f,), False, "backpressure")
        return b._update(chunk, UserCommand(1, "observe"), b.stop)[2]

    assert submit(1, 0, 1)["reset"] == "backpressure"
    assert submit(2, 1000, 1)["bridged_gap_ms"] == 1000
    assert submit(3, 1250, 2)["reset"] == "backpressure"
    assert submit(4, 5000, 2)["reset"] == "backpressure"


def test_voice_barge_in_and_final_without_device(monkeypatch, tmp_path):
    from helljumper.harness import voice

    async def blocks():
        for block in [b"\0\x08" * 640] * 32 + [b"\0" * 1280] * 14:
            yield block
            await asyncio.sleep(0)

    monkeypatch.setattr(voice, "microphone", blocks)
    monkeypatch.setattr(voice.shutil, "which", lambda name: name)
    monkeypatch.setattr(
        voice, "transcribe", AsyncMock(side_effect=["打开", "打开文档"])
    )
    weights = tmp_path / "voice.bin"
    weights.touch()

    async def collect():
        return [item async for item in voice.speech(weights, "zh")]

    assert asyncio.run(collect()) == [
        ("interrupt", ""),
        ("partial", "打开"),
        ("final", "打开文档"),
    ]


def test_silent_observer_probes_live_state_and_discards_stale_text():
    async def run():
        probe = AsyncMock(side_effect=[(2, 200, "old"), (5, 500, "ready")])
        planner = SimpleNamespace(
            config=Config(), decide=AsyncMock(return_value=Decision("WAIT", "", ""))
        )
        log = []
        c = Control(planner, "task", log.append, SimpleNamespace(probe=probe))
        c.update(Snapshot(6, 600, Image.new("RGB", (2, 2)), b"png"))
        c.observe(
            SimpleNamespace(
                frame=4,
                pts_ms=400,
                event="Silence",
                metrics={"page_refresh": True},
                raw="",
            )
        )
        await c.supplement()
        assert not c.observations and log[-1]["status"] == "stale"
        await c.supplement()
        await c.supplement()
        assert probe.await_count == 2
        await c.ask(c.latest)
        assert planner.decide.call_args.args[1]["observations"] == [
            {"ms": 500, "source": "prompted", "text": "ready"}
        ]
        assert "ready" not in json.dumps(log)

    asyncio.run(run())


def test_stdio_plans_in_distinct_threads_and_rejects_model_substitution():
    import pytest

    from helljumper.harness.codex_stdio import CodexStdio

    async def run():
        server = CodexStdio("unused", "vision")
        server.temp = SimpleNamespace(name="/tmp", cleanup=lambda: None)
        server.proc = SimpleNamespace(returncode=0, communicate=AsyncMock())
        server.start = AsyncMock()
        server.request = AsyncMock(
            side_effect=[
                {"model": "vision", "thread": {"id": "a"}},
                {"turn": {"id": "1"}},
                {},
                {"model": "vision", "thread": {"id": "b"}},
                {"turn": {"id": "2"}},
                {},
                {"model": "other", "thread": {"id": "c"}},
            ]
        )
        events = []
        for tid, turn in [("a", "1"), ("b", "2")]:
            events.extend(
                [
                    {
                        "method": "item/completed",
                        "params": {
                            "threadId": tid,
                            "turnId": turn,
                            "item": {"type": "agentMessage", "text": tid},
                        },
                    },
                    {
                        "method": "turn/completed",
                        "params": {
                            "threadId": tid,
                            "turn": {"id": turn, "status": "completed"},
                        },
                    },
                ]
            )
        server.receive = AsyncMock(side_effect=events)
        for value in ["a", "b"]:
            assert await server.decide(b"abc", "rules", {}, {}) == value
        calls = server.request.call_args_list
        assert all(calls[i].args[1]["ephemeral"] for i in [0, 3])
        assert [calls[i].args[1]["threadId"] for i in [1, 4]] == ["a", "b"]
        with pytest.raises(RuntimeError, match="different decision model"):
            await server.decide(b"abc", "rules", {}, {})

    asyncio.run(run())


def test_wait_uses_new_pixels_and_has_a_bounded_heartbeat():
    async def run():
        c = Control(
            SimpleNamespace(config=Config(wait_heartbeat_s=0.05)), "", lambda _: None
        )
        base = Image.new("RGB", (160, 90))
        first = Snapshot(1, 0, base, b"")
        c.update(first)
        waiting = asyncio.create_task(c.wait_for_change(first))
        await asyncio.sleep(0)
        flicker = base.copy()
        flicker.putpixel((1, 1), (255, 255, 255))
        c.update(Snapshot(2, 250, flicker, b""))
        await asyncio.sleep(0)
        assert not waiting.done()
        button = base.copy()
        button.paste("white", (80, 40, 90, 46))
        c.update(Snapshot(3, 500, button, b""))
        assert await waiting == "changed"
        assert await c.wait_for_change(first) == "changed"
        assert await c.wait_for_change(c.latest) == "heartbeat"

    asyncio.run(run())


def test_click_can_survive_distant_content_loading_only_with_stable_context():
    from helljumper.harness.control import consistent

    before = Image.new("RGB", (800, 600), "white")
    after = before.copy()
    click = Decision("CLICK", "500 500", "")
    after.paste("black", (0, 500, 800, 600))
    assert consistent(before, after, click)
    for verb, args in (
        ("TYPE", "x"),
        ("DONE", ""),
        ("DRAG", "500 500 100 100"),
        ("DOUBLE_CLICK", "500 500"),
    ):
        assert not consistent(before, after, Decision(verb, args, ""))
    local = after.copy()
    local.paste("black", (460, 300, 490, 330))
    assert not consistent(before, local, click)
    after.paste("black", (0, 0, 800, 150))
    assert not consistent(before, after, click)


def test_capture_change_rejects_late_probe_before_model_refresh():
    async def run():
        def snapshot(n, color):
            return Snapshot(n, n * 250, Image.new("RGB", (160, 90), color), b"png")

        async def probe(minimum):
            c.update(snapshot(70, "navy"))
            return 68, 17000, "previous page"

        planner = SimpleNamespace(
            config=Config(), decide=AsyncMock(return_value=Decision("WAIT", "", ""))
        )
        rows = []
        c = Control(planner, "goal", rows.append, SimpleNamespace(probe=probe))
        c.update(snapshot(68, "white"))
        await c.supplement()
        assert rows[-1]["status"] == "stale"
        c.observe(
            SimpleNamespace(
                event="Observe", metrics={}, raw="previous page", frame=69, pts_ms=17250
            )
        )
        await c.ask(c.latest)
        context = planner.decide.call_args.args[1]
        assert not context["observations"] and "frame" not in context["stream"]
        c.observe(
            SimpleNamespace(
                event="Observe", metrics={}, raw="current page", frame=72, pts_ms=18000
            )
        )
        c.update(snapshot(72, "navy"))
        await c.ask(c.latest)
        assert (
            planner.decide.call_args.args[1]["observations"][0]["text"]
            == "current page"
        )

    asyncio.run(run())


def test_wait_for_changed_page_after_stale_probe():
    async def run():
        def frame(n, color):
            return Snapshot(n, 250 * n, Image.new("RGB", (160, 90), color), b"png")

        async def probe(minimum):
            control.update(frame(350, "navy"))
            return 347, 86750, "old screen"

        planner = SimpleNamespace(
            config=Config(), decide=AsyncMock(return_value=Decision("WAIT", "", ""))
        )
        log = []
        control = Control(planner, "goal", log.append, SimpleNamespace(probe=probe))
        control.update(frame(347, "white"))
        pending = asyncio.create_task(control.supplement())
        await asyncio.sleep(0)
        assert not pending.done()
        control.update(frame(351, "navy"))
        control.observe(
            SimpleNamespace(
                event="Observe",
                metrics={"page_refresh": True},
                raw="new screen",
                frame=351,
                pts_ms=87750,
            )
        )
        await pending
        await control.ask(control.latest)
        assert [r["status"] for r in log if r["event"] == "probe"] == ["stale"]
        assert planner.decide.call_args.args[1]["observations"] == [
            {"ms": 87750, "text": "new screen", "source": "spontaneous"}
        ]

    asyncio.run(run())
