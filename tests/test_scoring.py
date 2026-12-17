from benchmarks.events import score
from benchmarks.score_vision import assess


def test_event_deadline_duplicates_and_repeated_state():
    def response(pts, arrival, value):
        return {"pts_ms": pts, "arrival_ms": arrival, "raw": value}

    changes = [(100, "RETRY"), (500, "WAIT"), (900, "RETRY")]
    observed = [
        response(100, 200, "</Response> RETRY"),
        response(200, 300, "RETRY"),
        response(500, 600, "WAIT"),
        response(900, 1200, "RETRY"),
    ]
    assert score(changes, 1200, observed) == {
        "tp": 1,
        "fp": 1,
        "fn": 1,
        "latency_ms": [100],
    }
    assert score(changes, 1200, [])["fn"] == 2


def test_retained_truth_catches_wrong_target_and_early_retry():
    truth = [
        {"event": "loading", "rows": {"C": [482, 177]}},
        {"event": "ready", "display_call_ns": 100},
        {"event": "detail_B", "display_call_ns": 120},
    ]
    pred = {
        "case": "retarget",
        "seed": 0,
        "events": [
            {"result": "cancelled"},
            {
                "result": "sent",
                "generation": 2,
                "dispatch_ns": 110,
                "box": [0.799, 0.51, 0.801, 0.52],
            },
            {"result": "verified"},
        ],
    }
    result = assess(pred, truth)
    assert result["wrong_clicks"] == 1 and not result["passed"]
    truth[2]["event"] = "detail_C"
    assert assess(pred, truth)["passed"]
    pred.update(case="retry", events=[{"result": "notify_retry", "observed_ns": 90}])
    truth[1]["event"] = "retry"
    assert not assess(pred, truth[:2])["passed"]


def test_paired_window_runs_require_same_layout_and_code(tmp_path):
    import json

    import pytest

    from benchmarks.compare_vision import pair

    def save(folder, model, code="same", x=1):
        folder.mkdir(exist_ok=True)
        with (folder / "records.jsonl").open("w") as out:
            for case in ("open", "retarget", "retry", "stop", "unchanged"):
                pred = {
                    "case": case,
                    "seed": 0,
                    "source": "ScreenCaptureKit",
                    "protocol": "v1",
                    "code": code,
                    "bits": 16,
                    "backend": model,
                    "revision": model,
                    "events": [],
                }
                truth = [{"event": "loading", "rows": {"B": [x, 2], "C": [3, 4]}}]
                print(json.dumps({"prediction": pred, "truth": truth}), file=out)

    a, b = tmp_path / "a", tmp_path / "b"
    save(a, "stream")
    save(b, "frame")
    assert pair(a, b, 1)["cases"]["open"]["passed"] == [0, 0]
    save(b, "frame", x=5)
    with pytest.raises(ValueError, match="ground truth"):
        pair(a, b, 1)
    save(b, "frame", code="modified")
    with pytest.raises(ValueError, match="Incompatible"):
        pair(a, b, 1)
