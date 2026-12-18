from dataclasses import replace

import av
import pytest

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
        video.codec_context.width, video.codec_context.height = 640, 360
        for frame in synthetic():
            output.mux(video.encode(av.VideoFrame.from_image(frame.pixels)))
        output.mux(video.encode())
    result = chunks(replay(path))
    assert len(result) == 25
    assert all(c.complete and len(c.frames) == 2 for c in result)
