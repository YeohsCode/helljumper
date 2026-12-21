"""Validate input handling and archived traces. These tests do not run inference."""

import json
import wave
from pathlib import Path

import pytest

from helljumper.cli import parser
from helljumper.models.weights import MANIFEST, MINICPM
from helljumper.streaming.duplex import audio_unit, open_audio

REPORT = Path("benchmarks/integration/minicpm-duplex-2026-12-21.json")


def test_duplex_requires_exactly_one_source():
    with pytest.raises(SystemExit):
        parser().parse_args(["duplex"])
    with pytest.raises(SystemExit):
        parser().parse_args(["duplex", "--video", "input.mkv", "--window", "42"])
    args = parser().parse_args(["duplex", "--window", "42", "--fps", "2"])
    assert args.window == 42 and args.fps == 2 and args.video is None


def write_audio(path, rate):
    with wave.open(str(path), "wb") as w:
        w.setparams((1, 2, rate, 0, "NONE", ""))
        w.writeframes(b"\x00\x80" * 16000 + b"\x00\x40")


def test_wrong_sample_rate_rejected(tmp_path):
    path = tmp_path / "input.wav"
    write_audio(path, 8000)
    with pytest.raises(ValueError, match="16 kHz"), open_audio(path):
        pass


def test_real_pcm_boundaries(tmp_path):
    pytest.importorskip("numpy")
    path = tmp_path / "input.wav"
    write_audio(path, 16000)
    with open_audio(path) as stream:
        block, n = audio_unit(stream)
        assert n == 16000 and (block == -1).all()
        block, n = audio_unit(stream)
        assert n == 1 and block[0] == 0.5 and len(block) == 16000
        assert not block[1:].any()
        block, n = audio_unit(stream)
        assert n == 0 and not block.any()
    path.write_bytes(path.read_bytes()[:-2])
    with open_audio(path) as stream:
        audio_unit(stream)
        with pytest.raises(ValueError, match="Truncated"):
            audio_unit(stream)


def test_duplex_archive_links_frames_and_turns():
    report = json.loads(REPORT.read_bytes())
    assert report["provenance"]["checkpoint"] == MANIFEST[MINICPM]
    assert report["packing"]["layers"] == 252 and report["packing"]["different"] == 0
    assert report["upstream"]["ast"] == report["release"]["ast"]
    modes = set()
    for rows in report["runs"].values():
        start, *units, summary = rows
        assert start["event"] == "duplex_start"
        assert start["revision"] == MANIFEST[MINICPM]["revision"]
        assert len({r["session"] for r in rows}) == 1
        assert summary["event"] == "duplex_summary" and summary["actions"] == 0
        kv = start["anchor_tokens"]
        frames, parts, responses = [], [], []
        commit = 0
        for unit in units:
            modes.add(unit["mode"])
            assert unit["kv_before"] == kv < unit["kv_prefilled"]
            kv = unit["kv_after"]
            # Listen and speak token IDs of the pinned checkpoint.
            assert unit["generated_ids"][0] == (151705 if unit["is_listen"] else 151706)
            assert (
                unit["vision_embeddings"]
                == len(unit["frames"])
                == len(unit["frame_times_ms"])
            )
            assert unit["audio_embeddings"] == int(unit["mode"] == "OMNI")
            if unit["mode"] == "TEXT":
                assert not unit["frames"] and unit["question"]
            else:
                frames.extend(unit["frames"])
                assert unit["pts_ms"] == unit["frame_times_ms"][-1]
                commit += 1
            assert unit["frame"] == frames[-1] and unit["commit"] == commit
            if unit["is_listen"]:
                assert not unit["text"] and not unit["end_of_turn"]
            parts.append(unit["text"])
            if unit["end_of_turn"]:
                assert unit["response"] == ("".join(parts).strip() or None)
                parts.clear()
            else:
                assert unit["response"] is None
            if unit["response"]:
                responses.append(unit["response"])
        assert frames == sorted(set(frames))
        assert summary["submitted"] == len(frames)
        assert summary["received"] == len(frames) + summary["skipped_before_queue"]
        if start["all_frames"]:
            assert summary["skipped_before_queue"] == 0
            assert sum(u["audio_samples"] for u in units) == 48333
            assert frames == list(range(summary["received"]))
        assert summary["responses"] == len(responses)
        assert summary["units"] == commit
    assert modes == {"OMNI", "VISION", "TEXT"}


def test_every_frame_kept_with_its_original_timestamp():
    from PIL import Image

    from helljumper.contracts import Frame
    from helljumper.streaming.scheduler import ChunkScheduler

    with pytest.raises(SystemExit):
        parser().parse_args(
            ["duplex", "--video", "in.mkv", "--fps", "2", "--all-frames"]
        )
    times = [0, 82, 100, 998, 1000, 1133, 2020]
    scheduler = ChunkScheduler(1, 1000, keep_all=True)
    image = Image.new("RGB", (8, 8))
    chunks = []
    for i, t in enumerate(times):
        chunks.extend(scheduler.push(Frame(i, t, image)))
    chunks.extend(scheduler.finish())
    assert [[f.pts_ms for f in c.frames] for c in chunks] == [
        times[:4],
        times[4:6],
        times[6:],
    ]
    assert not any(c.reset for c in chunks)
