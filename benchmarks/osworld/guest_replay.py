"""Real EfficientStream cache diagnostics on a recorded Ubuntu frame sequence.

Decode is offline and cannot establish concurrent hybrid execution or a task score.
"""

import argparse
import ast
import hashlib
import json
import threading
from pathlib import Path

from PIL import Image

from helljumper.contracts import Frame, UserCommand, VideoChunk
from helljumper.models.weights import MANIFEST
from helljumper.provenance import execution_manifest
from helljumper.streaming.backend import PROBE_QUESTION, load

from .prepare import DEFAULT, RELEASE, digest, inputs, verify_tasks
from .replay_observer import fingerprint


def replay(args):
    if args.out.exists():
        raise FileExistsError(args.out)
    report = {
        "scope": "actual EfficientStream inference on recorded Ubuntu frame sequence; offline decode, not concurrent hybrid execution or task acceptance",
        "score": None,
        "accepted": False,
        "language_linear_bits": args.bits,
        "max_pixels": args.max_pixels,
        "provenance": execution_manifest(
            Path(__file__).resolve().parents[2], MANIFEST["efficientstream-mlx"]
        ),
        "updates": [],
        "questions": [],
    }
    try:
        run = json.loads((args.run / "run.json").read_text())
        _, tasks = inputs(args.root, "streaming")
        if (
            run["release"] != RELEASE
            or run["task_sha256"].get(args.task) != tasks[args.task]
        ):
            raise ValueError("Source run does not match pinned task/release")
        verify_tasks(args.root, {args.task: tasks[args.task]})
        episode = next(row for row in run["episodes"] if row["task_id"] == args.task)
        report["capture_provenance"] = {
            "run_sha256": digest(args.run / "run.json"),
            "host_provenance": run["host_provenance"],
            "runtime_code_sha256": run["runtime_code_sha256"],
            "task_sha256": run["task_sha256"],
            "evaluator_sha256": run["evaluator_sha256"],
            "environment": episode.get("environment"),
        }
        task = ast.parse(
            (
                args.root / f"evaluation_examples/task_class/task_{args.task}.py"
            ).read_text()
        )
        instruction = next(
            ast.literal_eval(n.value)
            for n in ast.walk(task)
            if isinstance(n, ast.Assign)
            and any(
                isinstance(t, ast.Name) and t.id == "instruction" for t in n.targets
            )
        )
        if (
            episode.get("instruction_sha256")
            != hashlib.sha256(instruction.encode()).hexdigest()
        ):
            raise ValueError("Episode instruction differs from pinned task")
        folder = args.run / args.task / "frames"
        manifest = folder / "frames.jsonl"
        report["frame_manifest_sha256"] = digest(manifest)
        rows = [json.loads(line) for line in manifest.read_text().splitlines()]
        selected = []
        for row in rows:
            if not args.start_ms <= row["ms"] < args.start_ms + args.duration_ms:
                continue
            if selected and row["ms"] - selected[-1]["ms"] < args.sample_ms:
                continue
            path = folder / row["path"]
            if (
                path.resolve().parent != folder.resolve()
                or digest(path) != row["sha256"]
            ):
                raise ValueError("Recorded frame path/checksum mismatch")
            selected.append(row)
        if len(selected) < 2:
            raise ValueError("Need at least two real recorded frames")
        report["selected_frames"] = selected
        engine = load(
            "efficientstream-mlx", 8000, bits=args.bits, max_pixels=args.max_pixels
        )
        command, stop = UserCommand(1, instruction), threading.Event()
        for offset in range(0, len(selected), 2):
            pair = selected[offset : offset + 2]
            frames = []
            for row in pair:
                with Image.open(folder / row["path"]) as image:
                    frames.append(Frame(row["frame"], row["ms"], image.convert("RGB")))
            chunk = VideoChunk(pair[0]["ms"], pair[-1]["ms"] + 1, tuple(frames), True)
            kind, raw, metrics = engine.update(chunk, command, stop)
            report["updates"].append(
                {
                    "frames": [r["frame"] for r in pair],
                    "event": kind,
                    "raw": raw,
                    "metrics": metrics,
                    "comparison": engine.last_comparison,
                }
            )
            before, calls = fingerprint(engine), engine.vision_calls
            text = engine.stream_question(PROBE_QUESTION, limit=64, stop=stop)
            report["questions"].append(
                {
                    "frame": pair[-1]["frame"],
                    "scope": "post_update_committed_cache",
                    "question": PROBE_QUESTION,
                    "raw": text,
                    "generation": engine.last_answer,
                    "additional_vision_calls": engine.vision_calls - calls,
                    "state_before_sha256": before,
                    "state_after_sha256": fingerprint(engine),
                }
            )
        report["status"] = "executed_diagnostic"
        report["mechanism_checks"] = {
            "anchor_has_zero_visual_tokens": engine.pad_id not in engine.system_ids,
            "questions_encode_zero_images": all(
                q["additional_vision_calls"] == 0 for q in report["questions"]
            ),
            "questions_preserve_committed_state": all(
                q["state_before_sha256"] == q["state_after_sha256"]
                for q in report["questions"]
            ),
        }
    except Exception as error:  # noqa: BLE001 - preserve genuine inference failures
        report.update(
            status="unavailable_or_failed", error=f"{type(error).__name__}: {error}"
        )
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n")
    print(
        json.dumps(
            {
                "status": report["status"],
                "updates": len(report["updates"]),
                "out": str(args.out),
            }
        )
    )
    return report["status"] == "executed_diagnostic"


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run", type=Path, required=True)
    parser.add_argument("--root", type=Path, default=DEFAULT)
    parser.add_argument("--task", default="052")
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--bits", type=int, choices=(4, 8, 16), default=16)
    parser.add_argument(
        "--max-pixels",
        type=int,
        choices=(230400, 518400, 921600, 2073600),
        default=230400,
    )
    parser.add_argument("--start-ms", type=int, default=0)
    parser.add_argument("--duration-ms", type=int, default=12000)
    parser.add_argument("--sample-ms", type=int, default=500)
    args = parser.parse_args()
    if args.start_ms < 0 or min(args.duration_ms, args.sample_ms) <= 0:
        parser.error("Invalid sampling interval")
    raise SystemExit(0 if replay(args) else 2)
