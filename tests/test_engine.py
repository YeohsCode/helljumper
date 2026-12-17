"""Regression tests for turn boundaries, quiet replies and eviction."""

import threading
from types import SimpleNamespace

import pytest
from PIL import Image

from helljumper.contracts import Frame, UserCommand, VideoChunk
from helljumper.streaming.sources import synthetic


@pytest.mark.parametrize("reply", ["quiet", "limit", "end"])
def test_complete_turn_eviction(monkeypatch, reply):
    mx = pytest.importorskip("mlx.core")
    from helljumper.models import efficientstream_mlx as es

    monkeypatch.setattr(es, "require_headroom", lambda reserve: None)

    class Tokens:
        def encode(self, text, **kwargs):
            if text == "<|im_end|>\n":
                return SimpleNamespace(ids=[81, 82])
            assert text.startswith("<|im_start|>")
            prefix = [10, 81] if text.startswith("<|im_start|>system") else []
            return SimpleNamespace(ids=prefix + [11] + [90] * 220 + [12])

        def decode(self, ids, **kwargs):
            return str(ids)

    class Recurrent(list):
        @property
        def state(self):
            return list(self)

        @state.setter
        def state(self, value):
            self[:] = value

    class Layer:
        keys = True

        def __init__(self):
            self.state = (mx.zeros((1, 1, 0, 1), dtype=mx.int32),) * 2

        @property
        def offset(self):
            return self.state[0].shape[2]

    engine = es.Engine.__new__(es.Engine)
    engine.lm = SimpleNamespace(
        make_cache=lambda: (
            [Layer() for _ in range(6)]
            + [Recurrent([mx.array(1), mx.array(1)]) for _ in range(18)]
        )
    )
    engine.streaming = True
    engine.refresh_pages = True
    engine.window_ms = 200
    engine.max_pixels = 230400
    engine.reuse_visual = False
    engine.pad_id = 90
    engine.pad = "<|video_pad|>"
    engine.tok = Tokens()
    engine.quiet = {20, 21, 22, 23}
    engine.ends = {81}
    engine.reset()

    # Store token IDs in place of projections so slicing can be asserted exactly.
    def forward(ids, coords, features=None):
        if features is not None and engine.page_index:
            for layer in engine.recurrent:
                assert layer[0].item() == 2
            for layer in engine.kv:
                assert layer.state[0].reshape(-1).tolist() == [10, 81]
        for layer in engine.recurrent:
            layer[0] = mx.array(2 if ids == [10, 81] else 3)
        for layer in engine.kv:
            layer.state = tuple(
                mx.concatenate([a, mx.array(ids).reshape(1, 1, -1, 1)], axis=2)
                for a in layer.state
            )
        return {"quiet": 20 + i, "limit": 30 + i, "end": 81}[reply]

    engine.forward = forward
    engine.encode_frames = lambda *args: SimpleNamespace(shape=(220,))
    frames = tuple(synthetic(duration_ms=60))
    expected = []
    for i in range(4):
        chunk = VideoChunk(i * 200, (i + 1) * 200, frames, True)
        _, _, stats = engine.update(chunk, UserCommand(1, "observe"), threading.Event())
        tail = {"quiet": [20 + i], "limit": [30 + i] * 64, "end": []}[reply]
        expected.append(
            ([10, 81] if i == 0 else []) + [11] + [90] * 220 + [12] + tail + [81, 82]
        )
        assert not stats["page_refresh"]
        if i == 3:
            assert stats["evictions"] == 1
            del expected[1]
        assert [length for _, length in engine.turns] == list(map(len, expected))
        for layer in engine.kv:
            assert layer.state[0].reshape(-1).tolist() == [
                token for turn in expected for token in turn
            ]

    # A new page must drop the pinned first picture and the recurrent state
    # together, keeping the system prefix exactly once.
    new = Frame(9, 800, Image.new("RGB", (640, 360), "black"))
    _, _, stats = engine.update(
        VideoChunk(800, 1000, (new, new), True),
        UserCommand(1, "observe"),
        threading.Event(),
    )
    assert stats["page_refresh"] and len(engine.turns) == 1
    assert stats["cache_hits"] == 1
    for layer in engine.kv:
        assert layer.state[0].reshape(-1).tolist() == [10, 81] + expected[-1]


def test_page_change_waits_for_stable_pixels():
    pytest.importorskip("mlx.core")
    from helljumper.models.efficientstream_mlx import Engine

    engine = Engine.__new__(Engine)
    engine.previous_preview = engine.page = None
    old = Frame(0, 0, Image.new("RGB", (640, 360), "white"))
    cursor = Frame(1, 100, old.pixels.copy())
    cursor.pixels.paste("black", (41, 12, 57, 28))
    new = Frame(2, 200, old.pixels.copy())
    new.pixels.paste("blue", (80, 80, 140, 120))
    assert not engine.page_changed((old, cursor))
    assert not engine.page_changed((old, new))
    assert engine.page_changed((new, new))
    assert not engine.page_changed((new,))
    assert not engine.page_changed((old,))
    assert engine.page_changed((old,))
