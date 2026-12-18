from dataclasses import replace

import pytest

from helljumper.executor.guard import Evidence
from helljumper.harness.grounding import Region, match_label, parse_point
from helljumper.harness.quote import QuoteTask
from helljumper.harness.vision import parse_reading
from helljumper.platforms.macos import memory


def test_supplier_and_number_come_from_video():
    item = parse_reading("</Response> OPEN C NOV-5492 125 789", "C")
    assert item.state == "ready" and item.detail == "NOV-5492"
    assert item.box == pytest.approx((0.124, 0.788, 0.126, 0.79))
    task = QuoteTask(17, "C")
    e = Evidence(1, 17, 1, 1, 200, "C", True, item.box)
    assert task.observe(item.state, e, 202, lambda _: None, item.detail) == "sent"
    assert (
        task.observe("detail", replace(e, frame=2), 300, pytest.fail, "NOV-5493")
        == "wrong_detail"
    )
    assert parse_reading("RETRY", "B").state == "retry"
    for invalid in (
        "OPEN B A12 12 12",
        "OPEN C A12 1001 10",
        "OPEN C A12 1 5 extra",
        "已打开",
        "OPEN C null",
    ):
        assert parse_reading(invalid, "C").state != "ready"


def test_grounding_rejects_ambiguous_labels_and_invalid_points():
    a = Region("打开", (0.1, 0.2, 0.3, 0.4), 0.9, "ocr")
    assert match_label([a], "点击打开") is a
    assert match_label([a, replace(a, box=(0.2, 0.3, 0.4, 0.5))], "点击打开") is None
    assert parse_point("[1000,0]") == (1, 0)
    assert parse_point("[20,30,40,50]") is None
    assert parse_point("[1001,30]") is None


def test_mac_pressure_and_reserve():
    snapshot = memory.Memory(2 * memory.GIB, 4 * memory.GIB, 0, 1)
    assert snapshot.allows(total_bytes=20 * memory.GIB)
    assert not snapshot.allows(1, total_bytes=20 * memory.GIB)
    assert not replace(snapshot, pressure=2).allows(total_bytes=20 * memory.GIB)
    assert not replace(snapshot, unused=0).allows(total_bytes=20 * memory.GIB)
    measured = replace(snapshot, unused=0, available=8 * memory.GIB)
    assert measured.allows(4 * memory.GIB, total_bytes=20 * memory.GIB)
    assert not replace(measured, pressure=2).allows(total_bytes=20 * memory.GIB)


def test_appkit_hit_testing_rejects_disabled_and_resolves_selected_button(capsys):
    A = pytest.importorskip("AppKit")
    from fixtures.quote.app import Fixture
    from fixtures.quote.visual import point_action

    app = A.NSApplication.sharedApplication()
    app.setActivationPolicy_(A.NSApplicationActivationPolicyAccessory)
    fixture = Fixture.alloc().init()
    fixture.manual_clock = True
    fixture.start_(0)
    try:
        x, y = fixture.rows["B"]
        box = (x / 640, y / 360, (x + 88) / 640, (y + 40) / 360)
        with pytest.raises(RuntimeError, match="No clickable surface"):
            point_action(fixture.window, box, False)
        fixture.ready_(None)
        point_action(fixture.window, box, False)
        assert "detail_B" in capsys.readouterr().out
    finally:
        fixture.window.setDelegate_(None)
        fixture.window.close()
