"""Use the unchanged prestart experiment on new cases. Check the prior source hashes."""

import argparse
import asyncio
import hashlib
import json
from pathlib import Path

from .live_unseen import schedule
from .speed_trial import PRESTART, SpeedTrial

CASES = Path(__file__).with_suffix(".json")
PRIOR = Path("benchmarks/integration/prestart-2026-12-21/main/01-A.jsonl")


def check_sources():
    with PRIOR.open() as log:
        cfg = json.loads(next(log))
    for section in ("sha256", "batch_files", "speed_files"):
        for name, digest in cfg[section].items():
            if name == PRESTART.name:
                continue
            files = [Path("research") / name, *Path("src/helljumper").rglob(name)]
            if not any(
                p.is_file() and hashlib.sha256(p.read_bytes()).hexdigest() == digest
                for p in files
            ):
                raise RuntimeError(f"Experiment source changed: {name}")


if __name__ == "__main__":
    check_sources()
    tasks = schedule(CASES)
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--window", type=int, required=True)
    p.add_argument("--region", type=int, nargs=4, required=True)
    p.add_argument("--run", choices=list(tasks), required=True)
    p.add_argument("--out", type=Path, required=True)
    p.set_defaults(
        cases=CASES,
        driver="chrome",
        capacity=12,
        arm="efficient",
        prestart=True,
        reuse_only=False,
        require_timing=True,
    )
    args = p.parse_args()
    task = tasks[args.run]
    args.city, args.goal, args.literal = task["key"], task["goal"], task["text"]
    if args.out.name != args.run or args.literal not in args.goal:
        p.error("Invalid run folder or literal")
    asyncio.run(SpeedTrial(args).run_live())
