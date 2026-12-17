from dataclasses import replace

import pytest

from helljumper.executor.guard import Evidence, FixtureGuard, global_center
from helljumper.harness.quote import QuoteTask


def test_retina_monitor_left_of_main():
    assert global_center((0.25, 0.25, 0.75, 0.75), (-1000, -100), (2000, 1000), 2) == (
        -500,
        150,
    )


e = Evidence(1, 42, 7, 14, 500, "B", True, (0.1, 0.2, 0.4, 0.5))


@pytest.mark.parametrize(
    "change",
    [
        {"version": 8},
        {"generation": 0},
        {"window": 17},
        {"target": "C"},
        {"enabled": False},
        {"bbox": (0, 0, 2, 1)},
        {"observed_ms": 100},
    ],
)
def test_guard(change):
    guard = FixtureGuard(42)
    guard.change("B")
    current = replace(e, **change)
    guard.enqueue(e if "version" in change else current, "cmd")
    assert guard.dispatch(current, 550, pytest.fail) != "sent"


def test_dedup_takeover_retarget():
    guard = FixtureGuard(42)
    sent = []
    guard.change("B")
    for key in ["one", "one", "two"]:
        guard.enqueue(e, key)
        guard.dispatch(e, 550, sent.append)
    assert sent == [e]
    guard.enqueue(e, "third")
    guard.change("C")
    assert guard.dispatch(e, 600, pytest.fail) == "empty"
    assert not guard.enqueue(e, "late")
    guard.change()
    assert guard.stopped.is_set()


def test_verification_and_retry():
    task = QuoteTask(42)
    sent = []
    assert task.observe("loading", e, 500, sent.append) == "wait"
    assert task.observe("ready", e, 500, sent.append, detail="RFQ-248-B") == "sent"
    assert task.observe("detail", e, 500, sent.append, "RFQ-248-B") == "unverified"
    assert (
        task.observe("detail", replace(e, frame=15), 550, sent.append, "RFQ-248-B")
        == "verified"
    )
    assert sent == [e]
    task = QuoteTask(42)
    assert task.observe("retry", e, 500, pytest.fail) == "notify_retry"
    assert task.observe("ready", e, 520, pytest.fail) == "ignored"
