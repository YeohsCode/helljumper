"""Geometry and media-clock arithmetic only. No inference or GUI assertions."""

from dataclasses import replace

import pytest

from helljumper.streaming.live import flush_delay
from helljumper.streaming.scheduler import ChunkScheduler
from helljumper.streaming.sources import synthetic
from research.live_window import contains


@pytest.mark.parametrize("origin", [(-1600, 80), (1920, 0), (0, -1000), (160, 1080)])
def test_secondary_bounds(origin):
    x, y = origin
    display = (x, y, 1600, 1000)
    assert contains(display, (x, y, 1600, 1000))
    assert not contains(display, (x - 1, y, 100, 100))
    assert not contains(display, (x, y + 1, 100, 1000))
    assert not contains(display, (x, y, 0, 20))


def test_quiet_stream_seals_only_received_samples():
    schedule = ChunkScheduler(4, 1000)
    frame = replace(next(synthetic()), pts_ms=1400, callback_ns=2_000_000_000)
    assert flush_delay(schedule, 0) is None
    assert not schedule.push(frame)
    assert flush_delay(schedule, 2_800_000_000) == pytest.approx(0.2)
    assert flush_delay(schedule, 3_050_000_000) == 0
    assert schedule.finish()[0].frames == (frame,)
    assert not schedule.finish() and flush_delay(schedule, 6_000_000_000) is None
    later = replace(frame, frame=1, pts_ms=6000, callback_ns=6_600_000_000)
    assert not schedule.push(later)
    assert schedule.finish()[0].reset == "missing_samples"


def test_timing_does_not_extend_a_late_slot_to_a_full_second():
    schedule = ChunkScheduler(4, 1000)
    frame = replace(next(synthetic()), pts_ms=0, callback_ns=1_000_000_000)
    for n, pts in enumerate((0, 280, 570, 790, 1130)):
        current = replace(
            frame, frame=n, pts_ms=pts, callback_ns=frame.callback_ns + pts * 1_000_000
        )
        chunks = schedule.push(current)
    assert len(chunks) == 1 and len(chunks[0].frames) == 4
    assert flush_delay(schedule, 2_180_000_000) == pytest.approx(0.82)


def test_media_sequence_and_zero_delay_tail():
    import asyncio
    from contextlib import aclosing

    from helljumper.streaming.live import live_samples

    async def collect():
        schedule = ChunkScheduler(4, 1000)
        base = next(synthetic())

        async def sequence():
            # Ordinary data only. Old callback times force an immediate tail flush.
            for i, stamp in enumerate((0, 25, 250, 500, 750, 1000)):
                yield replace(
                    base, frame=i, pts_ms=stamp, callback_ns=1 + stamp * 1_000_000
                )
            await asyncio.Event().wait()

        selected, sealed = [], []
        async with (
            asyncio.timeout(2),
            aclosing(live_samples(sequence(), lambda: schedule)) as stream,
        ):
            async for frame, sampled, chunks in stream:
                if sampled:
                    selected.append(frame.frame)
                sealed.extend(f.frame for chunk in chunks for f in chunk.frames)
                if frame is None:
                    break
        return selected, sealed

    selected, sealed = asyncio.run(collect())
    assert selected == sealed == [0, 2, 3, 4, 5]


def test_capture_rate_and_model_sampling_are_independent_options():
    from helljumper.cli import parser

    args = parser().parse_args(
        [
            "duplex",
            "--window",
            "123",
            "--capture-fps",
            "8",
            "--fps",
            "1",
            "--region",
            "10",
            "20",
            "100",
            "240",
        ]
    )
    assert args.capture_fps == 8 and args.fps == 1
    assert args.region == [10, 20, 100, 240]
