import json
import os
import subprocess
import sys

import pytest

from helljumper.models.temporal import native_state, pair_frames, positions, resize_grid
from helljumper.streaming.sources import synthetic


def test_mrope_positions():
    coords, nxt = positions([1, 9, 9, 9, 9, 9, 9, 2], 9, 2, 3, 1, 10)
    assert coords == [
        (10, 11, 11, 11, 11, 11, 11, 14),
        (10, 11, 11, 11, 12, 12, 12, 14),
        (10, 11, 12, 13, 11, 12, 13, 14),
    ]
    assert nxt == 15
    with pytest.raises(ValueError):
        positions([9], 9, 2, 2, 1, 0)


def test_temporal_padding():
    frames, labels = pair_frames(list(synthetic(duration_ms=100)))
    assert frames[-1] is frames[-2] and labels == [0.0165, 0.066]
    assert resize_grid(640, 360) == (11, 20)
    assert native_state("</Standby>") == "Standby"
    assert native_state("</Observe> hello") == "Observe"
    assert native_state("click here") == "unknown"


def cli(*args, root=None):
    env = os.environ.copy()
    if root:
        env["HELLJUMPER_MODELS"] = str(root)
    return subprocess.run(
        [
            sys.executable,
            "-c",
            "from helljumper.cli import main;raise SystemExit(main())",
            *args,
        ],
        text=True,
        capture_output=True,
        check=False,
        env=env,
    )


@pytest.mark.parametrize("name", ["efficientstream-mlx", "qwen-frame"])
def test_no_mock_fallback(name, tmp_path):
    result = cli(
        "bench", "replay", "--fixture", "quote", "--backend", name, root=tmp_path
    )
    assert (
        result.returncode == 2 and name in result.stderr and "missing" in result.stderr
    )
    assert not result.stdout


def test_jsonl():
    result = cli(
        "bench",
        "replay",
        "--fixture",
        "quote",
        "--fast",
        "--instruction",
        "secret text",
    )
    assert result.returncode == 0 and "secret text" not in result.stdout
    events = [json.loads(line) for line in result.stdout.splitlines()]
    assert all(e["backend"] == "mock" and "raw" not in e for e in events)
    assert events[-1]["updates"] == 25 and events[-1]["dropped_chunks"] == 0
