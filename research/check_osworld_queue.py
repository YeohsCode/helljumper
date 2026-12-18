"""Exercise the actual asynchronous backend on captured OSWorld-site frames."""

import asyncio
import hashlib
import json
from pathlib import Path

from PIL import Image

from helljumper.contracts import Frame, SessionConfig, UserCommand, VideoChunk
from helljumper.models.weights import MANIFEST
from helljumper.provenance import execution_manifest
from helljumper.streaming.backend import Backend


async def run(out):
    if out.exists():
        raise FileExistsError(
            "Use a fresh report path; previous evidence must remain intact"
        )
    root = Path(__file__).resolve().parents[1]
    report = {
        "scope": "real asynchronous inference and queued-generation cancellation on OSWorld-site screenshots; not live desktop execution or in-flight cancellation acceptance",
        "score": None,
        "accepted": False,
        "language_linear_bits": 4,
        "provenance": execution_manifest(root, MANIFEST["efficientstream-mlx"]),
        "events": [],
        "probe": None,
    }
    backend = Backend("efficientstream-mlx", bits=4)
    consumer = None
    started = False
    try:
        capture_dir = root / "benchmarks/osworld/captures/052-native"
        report["capture"] = json.loads((capture_dir / "input.json").read_text())
        for item in report["capture"]["frames"]:
            if (
                hashlib.sha256((capture_dir / item["path"]).read_bytes()).hexdigest()
                != item["sha256"]
            ):
                raise ValueError("OSWorld-site capture hash mismatch")
        home = Image.open(
            root / "benchmarks/osworld/captures/052-native/00-home.png"
        ).convert("RGB")
        paris = Image.open(
            root / "benchmarks/osworld/captures/052-native/01-paris-dropdown.png"
        ).convert("RGB")
        await backend.start(
            SessionConfig("osworld-site-queue", capacity=2, window_ms=2000)
        )
        started = True

        async def collect():
            async for event in backend.events():
                report["events"].append(event.record(include_text=True))

        consumer = asyncio.create_task(collect())

        def chunk(i, image):
            frame = Frame(i, i * 500, image)
            return VideoChunk(i * 500, (i + 1) * 500, (frame, frame), True)

        await backend.instruct(
            UserCommand(1, "Read the current destination field without acting.")
        )
        await backend.append(chunk(0, home))
        await backend.drain()
        await asyncio.sleep(0)
        # These are actual pending chunks, not a fabricated busy model.
        await backend.append(chunk(1, home))
        await backend.append(chunk(2, home))
        await backend.instruct(
            UserCommand(2, "Read the current destination field without acting.")
        )
        report["event_count_at_new_generation"] = len(report["events"])
        await backend.append(chunk(3, paris))
        await backend.drain()
        report["probe"] = await backend.probe(3)
        await backend.close()
        await consumer
        later = report["events"][report["event_count_at_new_generation"] :]
        report["status"] = "executed_diagnostic"
        report["checks"] = {
            "new_generation_has_real_update": any(
                e["generation"] == 2 and e["event"] != "gap" for e in later
            ),
            "no_previous_generation_events_after_switch": all(
                e["generation"] == 2 for e in later
            ),
        }
    except Exception as error:  # noqa: BLE001 - preserve actual error without substitutes
        report.update(
            status="unavailable_or_failed", error=f"{type(error).__name__}: {error}"
        )
    finally:
        if started and not backend.closed:
            try:
                await backend.close()
            except Exception as error:  # noqa: BLE001 - cleanup failures remain evidence
                report["cleanup_error"] = str(error)
        if consumer and not consumer.done():
            consumer.cancel()
        if consumer:
            await asyncio.gather(consumer, return_exceptions=True)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n")
    print(json.dumps({"status": report["status"], "out": str(out)}))
    return report["status"] == "executed_diagnostic"


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    raise SystemExit(0 if asyncio.run(run(args.out)) else 2)
