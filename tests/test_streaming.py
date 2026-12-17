import asyncio
import threading
from dataclasses import replace

import av
import pytest

from helljumper.contracts import SessionConfig, UserCommand
from helljumper.models.mock import Mock
from helljumper.streaming.backend import Backend
from helljumper.streaming.scheduler import ChunkScheduler
from helljumper.streaming.sources import replay, synthetic


def chunks(source, fps=10, ms=200):
    scheduler = ChunkScheduler(fps, ms)
    return [
        chunk for frame in source for chunk in scheduler.push(frame)
    ] + scheduler.finish()


@pytest.mark.parametrize("ms,total", [(1000, 5), (500, 10), (200, 25), (100, 50)])
def test_chunk_counts(ms, total):
    result = chunks(synthetic(), ms=ms)
    assert len(result) == total
    assert all(chunk.complete for chunk in result)
    assert [f.frame for c in result for f in c.frames] == list(range(0, 150, 3))
    assert result[-1].end_ms == 5000


@pytest.mark.parametrize("fps", [1, 4, 5, 8, 10])
def test_sampler_independent(fps):
    result = chunks(synthetic(), fps, 1000)
    assert [len(c.frames) for c in result] == [fps] * 5


def test_tail_cancel_and_discontinuities():
    frames = list(synthetic(duration_ms=510))
    result = chunks(frames)
    assert [c.complete for c in result] == [True, True, False]
    assert result[-1].end_ms == 510
    s = ChunkScheduler(10, 200)
    assert not s.push(frames[0])
    s.cancel()
    assert not s.push(frames[8]) and not s.finish()
    result = chunks([frames[0], frames[9], frames[2], replace(frames[3], window=45)])
    assert [c.reset for c in result] == [
        None,
        "missing_samples",
        "clock_rewind",
        "source_changed",
    ]
    assert all(len(c.frames) == 1 for c in result)


def test_video_roundtrip(tmp_path):
    path = tmp_path / "quote.mp4"
    with av.open(str(path), "w") as output:
        video = output.add_stream("mpeg4", rate=30)
        video.cctx.width, video.cctx.height = 640, 360
        for frame in synthetic():
            output.mux(video.encode(av.VideoFrame.from_image(frame.pixels)))
        output.mux(video.encode())
    result = chunks(replay(path))
    assert len(result) == 25
    assert all(c.complete and len(c.frames) == 2 for c in result)
    mock = Mock()
    mock.reset()
    assert [mock.update(c, None, None)[0] for c in result].count("changed") == 1


def test_static_and_change():
    async def run():
        backend = Backend("mock")
        await backend.start(SessionConfig("s"))
        await backend.instruct(UserCommand(1, "private"))
        events = backend.events()
        for chunk in chunks(synthetic()):
            await backend.append(chunk)
            yield await asyncio.wait_for(anext(events), 2)
        await backend.close()
        assert await anext(events, None) is None

    async def check():
        events = [e async for e in run()]
        assert [e.event for e in events if e.event != "Silence"] == [
            "initial",
            "changed",
        ]
        assert all(
            e.backend == "mock" and "private" not in str(e.record()) for e in events
        )

    asyncio.run(check())


def test_overload():
    async def check():
        backend = Backend("mock")
        await backend.start(SessionConfig("s", capacity=1))
        for chunk in chunks(synthetic(duration_ms=400)):
            await backend.append(chunk)
        await backend.close()
        gap, update = [e async for e in backend.events()]
        assert gap.event == "gap" and gap.start_ms == 0 and gap.end_ms == 200
        assert update.metrics["reset"] == "backpressure"

    asyncio.run(check())


def test_interrupt_while_model_busy():
    async def check():
        backend = Backend("mock")
        await backend.start(SessionConfig("s"))
        entered = threading.Event()
        release = threading.Event()
        original = backend.engine.update

        def busy(*args):
            entered.set()
            release.wait(3)
            return original(*args)

        backend.engine.update = busy
        a, b = chunks(synthetic(duration_ms=400))
        await backend.append(a)
        await backend.append(b)
        assert await asyncio.to_thread(entered.wait, 1)
        await asyncio.wait_for(backend.instruct(UserCommand(2, "C")), 0.2)
        release.set()
        await backend.append(a)
        await backend.close()
        (event,) = [e async for e in backend.events()]
        assert event.generation == 2 and event.metrics["reset"] == "new_task"

    asyncio.run(check())


def test_fault_propagates_and_closes():
    async def check():
        backend = Backend("mock")
        await backend.start(SessionConfig("s"))

        def fail(*args):
            raise RuntimeError("inference failed")

        backend.engine.update = fail
        await backend.append(chunks(synthetic(duration_ms=100))[0])
        with pytest.raises(RuntimeError, match="inference failed"):
            await backend.close()
        assert await anext(backend.events(), None) is None

    asyncio.run(check())
