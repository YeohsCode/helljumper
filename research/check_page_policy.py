"""Real checkpoint diagnostic. Fixture screenshots do not establish OSWorld success."""

import argparse
import hashlib
import json
import platform
import subprocess
import threading
from importlib.metadata import version
from pathlib import Path

from PIL import Image

from helljumper.contracts import Frame, UserCommand, VideoChunk
from helljumper.models.weights import BACKENDS, MANIFEST
from helljumper.streaming.backend import load

ROOT = Path(__file__).resolve().parents[1]


def run(name, output, bits=None):
    if output.exists():
        raise FileExistsError(
            "Use a fresh report path; previous evidence must remain intact"
        )
    report = {
        "backend": name,
        "requested_language_linear_bits": bits,
        "checkpoint": MANIFEST[name],
        "upstream_base": subprocess.check_output(
            ["git", "rev-parse", "origin/main"], text=True
        ).strip(),
        "source_sha256": {
            str(p.relative_to(ROOT)): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted((ROOT / "src").rglob("*.py"))
        },
        "runtime": {k: version(k) for k in ("mlx", "mlx-vlm", "numpy")},
        "platform": platform.platform(),
        "scope": "real-model controlled diagnostic; no OSWorld or general semantic acceptance",
        "accepted": False,
        "updates": [],
        "questions": [],
    }
    engine = None
    try:
        engine = load(name, window_ms=2000, bits=bits)
        folder = ROOT / "benchmarks/evidence/titled-detail-cases"
        paths = [
            folder / f
            for f in (
                "00-B-amount-10000.png",
                "01-B-amount-12000.png",
                "02-C-amount-12000.png",
            )
        ]
        images = [Image.open(p).convert("RGB") for p in paths]
        report["inputs"] = [
            {
                "path": str(p.relative_to(ROOT)),
                "sha256": hashlib.sha256(p.read_bytes()).hexdigest(),
            }
            for p in paths
        ]
        stop = threading.Event()
        for i in range(12):
            # Hold B long enough for the first visual turn to expire, then test
            # B's own edit separately from replacing the panel with C.
            scene = 0 if i < 8 else 1 if i < 10 else 2
            question = (
                "B的详情变了吗?" if scene < 2 else "报价详情面板显示的信息变了吗?"
            )
            command = UserCommand(
                1,
                "只观察报价详情面板，逐字读取当前供应商及金额。",
                change_question=question,
            )
            frame = Frame(i, i * 500, images[scene])
            chunk = VideoChunk(i * 500, (i + 1) * 500, (frame, frame), True)
            kind, raw, metrics = engine.update(chunk, command, stop)
            report["updates"].append(
                {
                    "step": i,
                    "scene": scene,
                    "event": kind,
                    "raw": raw,
                    "metrics": metrics,
                    "pre_refresh_comparison": engine.last_comparison,
                }
            )
            if i in (7, 8, 10, 11):
                for text in (question, "报价详情面板当前显示哪个供应商，金额是多少？"):
                    before = engine.vision_calls
                    answer = engine.stream_question(text, limit=64)
                    report["questions"].append(
                        {
                            "step": i,
                            "scope": "post_update_committed_cache",
                            "question": text,
                            "answer": answer,
                            "additional_vision_calls": engine.vision_calls - before,
                        }
                    )
        report["status"] = "executed"
        report["mechanism_checks"] = {
            "first_visual_turn_expired": report["updates"][7]["metrics"]["evictions"]
            > 0,
            "follow_ups_encode_zero_images": all(
                q["additional_vision_calls"] == 0 for q in report["questions"]
            ),
            "refresh_requires_model_confirmation": all(
                not u["metrics"]["page_refresh"]
                or u["metrics"]["comparison_confirmed_change"]
                for u in report["updates"]
            ),
        }
    except Exception as error:  # noqa: BLE001 - preserve failures, exit nonzero, never substitute output
        report.update(
            status="unavailable_or_failed", error=f"{type(error).__name__}: {error}"
        )
        if engine is not None:
            report["last_comparison"] = engine.last_comparison
    finally:
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n")
    print(json.dumps({"status": report["status"], "output": str(output)}))
    return 0 if report["status"] == "executed" else 2


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--backend", choices=BACKENDS, default="efficientstream-mlx")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--bits", type=int, choices=(4, 8, 16))
    args = parser.parse_args()
    raise SystemExit(run(args.backend, args.output, args.bits))
