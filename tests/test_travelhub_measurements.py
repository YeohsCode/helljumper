import pytest

from research.travelhub_events import score
from research.travelhub_grounding import decode_point, grade


def test_pre_transition_source_cannot_match_even_when_delivered_late():
    report = score([100, 300], [111, 325, 470], 500, 150, sources=[99, 310, 320])
    assert report["missed_pts_ms"] == [100]
    assert report["delay_ms"] == [25]
    assert report["extra_wakes"] == 2


def test_one_notification_cannot_cover_two_changes():
    report = score([100, 180], [190], 300, 100)
    assert report["hits"] == 1
    assert report["missed_pts_ms"] == [180]


def test_click_bounds_and_abstention():
    assert grade([9, 0], [0, 0, 10, 1])
    assert not grade([10, 0], [0, 0, 10, 1])
    assert not grade(None, [0, 0, 10, 1])
    assert not grade([0, 0], None)
    with pytest.raises(ValueError):
        decode_point("{}", (1920, 1080))


def test_city_match_requires_complete_city_name_and_country():
    from research.travelhub_pair import city_match

    assert city_match("New York, United States", "New York")
    assert city_match("London, United Kingdom", "London")
    assert not city_match("New York Mills, United States", "New York")
    assert not city_match("Paris, Texas", "Texas")
    assert not city_match("Paris,", "Paris")
    assert not city_match("Paris", "Paris")


def test_real_capture_integrity_before_replay():
    import hashlib
    from pathlib import Path

    from research.travelhub_matrix import load_case

    folder = Path("benchmarks/osworld/captures/052-native")
    path = folder / "00-home.png"
    row = {
        "frame": 1,
        "ms": 0,
        "path": path.name,
        "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
    }
    frame = load_case(folder, row)
    assert frame.pixels.mode == "RGB"
    with pytest.raises(ValueError, match="Source changed"):
        load_case(folder, {**row, "sha256": "0" * 64})
