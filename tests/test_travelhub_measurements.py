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
