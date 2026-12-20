import asyncio
from types import SimpleNamespace

import pytest
from PIL import Image

from helljumper.harness.control import Control, Snapshot
from helljumper.harness.decision import Config, Decision
from helljumper.streaming.backend import Backend


def test_compact_precision_never_selected_implicitly():
    assert not Backend("efficientstream-mlx", bits=4).compact
    assert Backend("efficientstream-mlx", bits=4, compact=True).bits == 4
    for name, bits in [
        ("efficientstream-mlx", None),
        ("efficientstream-mlx", 8),
        ("qwen-frame", 4),
    ]:
        with pytest.raises(ValueError, match="Compact mode"):
            Backend(name, bits=bits, compact=True)


def test_model_override_and_silent_stream(tmp_path):
    path = tmp_path / "config.toml"
    path.write_text('[decision]\nmodel = "custom-vision"\nmax_calls = 5\n')
    config = Config.read(path, model=None)
    assert config.model == "custom-vision"
    assert config.observer == "efficientstream-mlx"
    assert Backend(config.observer).bits == 16
    assert (
        Config.read(path, observer="efficientstream-mlx").observer
        == "efficientstream-mlx"
    )
    config = Config.read(path, model="gpt-6.1-terra")
    assert config.model == "gpt-6.1-terra" and config.max_calls == 5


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


def test_observation_currentness_checks_the_actual_source_frame():
    from helljumper.harness.control import observation_current

    first = Image.new("RGB", (160, 90), "white")
    changed = first.copy()
    changed.paste("black", (40, 30, 100, 70))
    frames = [(1, first), (2, changed)]
    assert observation_current(1, frames, first)
    assert not observation_current(1, frames, changed)
    assert observation_current(2, frames, changed)
    assert not observation_current(0, frames, changed)
