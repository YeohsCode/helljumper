"""Real text-model check using recorded actual streaming observations; no live task score."""

import argparse
import asyncio
import hashlib
import json
from pathlib import Path

from helljumper.harness.decision import Config, Planner
from helljumper.harness.plan import plan_state
from helljumper.provenance import execution_manifest


async def run(args):
    if args.out.exists():
        raise FileExistsError(args.out)
    raw_source = args.source.read_bytes()
    source = next(
        json.loads(line)
        for line in raw_source.decode().splitlines()
        if json.loads(line).get("event") == "state_query"
    )
    report = {
        "scope": "real Terra reasoning on a recorded actual EfficientStream cache answer; historical text evidence, not live visual or GUI acceptance",
        "score": None,
        "accepted": False,
        "source_sha256": hashlib.sha256(raw_source).hexdigest(),
        "source_observation": source,
        "checks": [],
        "provenance": execution_manifest(Path(__file__).resolve().parents[1]),
    }
    planner = Planner(Config.read(Path("helljumper.toml")))
    try:
        for condition, expected in (
            ("the search controls include a Search button", True),
            (
                "the destination input contains Paris and a Paris suggestion has been selected",
                False,
            ),
        ):
            context = {
                "request_type": "verify_condition",
                "condition": condition,
                "video_state": source,
                "evaluation_scope": "Historical recorded observation. Judge only what the supplied facts establish at that source frame, not the desktop now.",
            }
            steps, raw = await plan_state(
                planner, context, "recorded-condition-check:1"
            )
            result = steps[0].kind == "CONFIRMED"
            report["checks"].append(
                {
                    "condition": condition,
                    "expected_from_recorded_facts": expected,
                    "confirmed": result,
                    "raw": raw,
                    "transport": dict(planner.session.last_call),
                    "usage": dict(planner.usage),
                }
            )
        report["status"] = (
            "recorded_text_checks_passed"
            if all(
                c["confirmed"] == c["expected_from_recorded_facts"]
                for c in report["checks"]
            )
            else "recorded_text_check_failed"
        )
    except Exception as error:  # noqa: BLE001 - retain genuine provider failures
        report.update(
            status="unavailable_or_failed", error=f"{type(error).__name__}: {error}"
        )
    finally:
        await planner.close()
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n")
    print(json.dumps({"status": report["status"], "out": str(args.out)}))
    return report["status"] == "recorded_text_checks_passed"


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    raise SystemExit(0 if asyncio.run(run(args)) else 2)
