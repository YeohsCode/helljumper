"""Actual EfficientStream inference on pinned OSWorld-site captures; no desktop score."""

import argparse
import ast
import hashlib
import json
import threading
from pathlib import Path

import numpy as np
from PIL import Image

from helljumper.contracts import Frame, UserCommand, VideoChunk
from helljumper.models.weights import MANIFEST
from helljumper.provenance import execution_manifest
from helljumper.streaming.backend import load

from .prepare import DEFAULT, PIN, digest, inputs, verify_tasks

SITE_PIN = "9b664c60c040d4d5f709367a616bf21b2f0765ff"


def fingerprint(engine):
    import mlx.core as mx

    h = hashlib.sha256()
    for layer in engine.cache:
        for value in layer.state:
            # NumPy's buffer protocol cannot represent MLX bfloat16. The
            # float32 cast is lossless for its values; retain the source dtype.
            array = np.asarray(
                value.astype(mx.float32) if value.dtype == mx.bfloat16 else value
            )
            h.update(str((array.shape, value.dtype)).encode())
            h.update(array.tobytes())
    return h.hexdigest()


def replay(manifest, out, root=DEFAULT, bits=16):
    if out.exists():
        raise FileExistsError(
            "Use a fresh report path; previous evidence must remain intact"
        )
    source = json.loads(manifest.read_text())
    key = source["task"]
    report = {
        "scope": "real EfficientStream inference on OSWorld-site screenshots; native browser replay, not official Ubuntu end-to-end evaluation",
        "score": None,
        "accepted": False,
        "release": PIN,
        "provenance": execution_manifest(
            Path(__file__).resolve().parents[2], MANIFEST["efficientstream-mlx"]
        ),
        "language_linear_bits": bits,
        "capture": source,
        "updates": [],
        "questions": [],
    }
    engine = None
    try:
        _, tasks = inputs(root, "streaming")
        if (
            key != "052"
            or source["task_sha256"] != tasks[key]
            or source["site_commit"] != SITE_PIN
        ):
            raise ValueError("Capture does not match the pinned task and official site")
        verify_tasks(root, {key: tasks[key]})
        frames = []
        for item in source["frames"]:
            path = Path(item["path"])
            if not path.is_absolute():
                path = manifest.parent / path
            if digest(path) != item["sha256"]:
                raise ValueError("Actual capture checksum mismatch")
            frames.append(Image.open(path).convert("RGB"))
        if len(frames) != 2:
            raise ValueError("Provide actual before and after captures")
        task = ast.parse(
            (root / f"evaluation_examples/task_class/task_{key}.py").read_text()
        )
        instruction = next(
            ast.literal_eval(n.value)
            for n in ast.walk(task)
            if isinstance(n, ast.Assign)
            and any(
                isinstance(t, ast.Name) and t.id == "instruction" for t in n.targets
            )
        )
        engine = load("efficientstream-mlx", 2000, bits=bits)
        stop = threading.Event()
        command = UserCommand(1, instruction)
        for i in range(8):
            image = frames[0 if i < 6 else 1]
            frame = Frame(i, i * 500, image)
            kind, raw, metrics = engine.update(
                VideoChunk(i * 500, (i + 1) * 500, (frame, frame), True), command, stop
            )
            report["updates"].append(
                {
                    "step": i,
                    "input": 0 if i < 6 else 1,
                    "raw": raw,
                    "event": kind,
                    "metrics": metrics,
                    "comparison": engine.last_comparison,
                }
            )
            if i in (5, 6, 7):
                question = "Read the destination search field and any open destination suggestion. Quote only visible text; do not infer it from the task goal."
                state, calls = fingerprint(engine), engine.vision_calls
                text = engine.stream_question(question, limit=64)
                report["questions"].append(
                    {
                        "step": i,
                        "scope": "post_update_committed_cache",
                        "question": question,
                        "raw": text,
                        "generation": engine.last_answer,
                        "additional_vision_calls": engine.vision_calls - calls,
                        "state_before_sha256": state,
                        "state_after_sha256": fingerprint(engine),
                    }
                )
        report["status"] = "executed_diagnostic"
        report["mechanism_checks"] = {
            "anchor_has_zero_visual_tokens": engine.pad_id not in engine.system_ids,
            "first_visual_turn_expired": report["updates"][5]["metrics"]["evictions"]
            > 0,
            "questions_encode_zero_images": all(
                q["additional_vision_calls"] == 0 for q in report["questions"]
            ),
            "questions_preserve_committed_state": all(
                q["state_before_sha256"] == q["state_after_sha256"]
                for q in report["questions"]
            ),
        }
    except Exception as error:  # noqa: BLE001 - preserve real failure and exit nonzero
        report.update(
            status="unavailable_or_failed", error=f"{type(error).__name__}: {error}"
        )
        if engine:
            report["last_comparison"] = engine.last_comparison
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n")
    print(json.dumps({"status": report["status"], "out": str(out)}))
    return report["status"] == "executed_diagnostic"


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--capture-manifest", type=Path, required=True)
    parser.add_argument("--root", type=Path, default=DEFAULT)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--bits", type=int, choices=(4, 8, 16), default=16)
    args = parser.parse_args()
    raise SystemExit(
        0 if replay(args.capture_manifest, args.out, args.root, args.bits) else 2
    )
