"""Paired, read-only MiniCPM tests on frozen TravelHub sequences."""

import argparse
import asyncio
import json
import time
from pathlib import Path

from helljumper.contracts import SessionConfig
from helljumper.models.weights import MANIFEST, MINICPM
from helljumper.provenance import execution_manifest
from helljumper.streaming.backend import Backend

from . import travelhub_plan, travelhub_soak
from .travelhub_matrix import load_case
from .travelhub_plan import INPUTS, PLAN, compare, sha
from .travelhub_soak import configure_study

PAGES = Path(__file__).with_name("minicpm_pages.json")
SOURCES = {"original": (INPUTS, "plan21"), "pages": (PAGES, "transfer21")}


async def run(root, path, inputs, frames, brief):
    plan = json.loads(PLAN.read_bytes())
    groups = json.loads(inputs.read_bytes())
    pixels = plan["settings"][0][2]
    backend = Backend(MINICPM, bits=4, max_pixels=pixels)
    with (root / path).open("x", buffering=1) as out:

        def emit(**data):
            print(json.dumps(data, ensure_ascii=False), file=out)

        emit(
            mode="minicpm",
            plan=sha(PLAN),
            inputs=sha(inputs),
            script=sha(Path(__file__)),
            runner=sha(Path(travelhub_plan.__file__)),
            profiler=sha(Path(travelhub_soak.__file__)),
            profile=[4, False, pixels],
            brief_comparison=brief,
            backend=MINICPM,
            provenance=execution_manifest(Path.cwd(), MANIFEST[MINICPM]),
        )
        started = time.monotonic()
        try:
            await backend.start(SessionConfig("minicpm-study", capacity=2))
            emit(load_ms=round(1000 * (time.monotonic() - started), 3))
            try:
                await configure_study(backend, brief)
                for generation, group in enumerate(groups, 1):
                    questions = {
                        key: template.format(field=group["field"])
                        for key, template in plan["questions"].items()
                    }
                    clips = [
                        tuple(load_case(frames, f) for f in case["frames"])
                        for case in group["cases"]
                    ]

                    def record(task=group["task"], **data):
                        emit(task=task, **data)
                        print(
                            path,
                            task,
                            data["frame"],
                            {k: v["text"] for k, v in data["answers"].items()},
                            flush=True,
                        )

                    await compare(
                        backend, None, "minicpm", generation, clips, questions, record
                    )
            finally:
                await backend.close()
        except BaseException as error:
            emit(failure=repr(error))
            raise


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("--source", choices=SOURCES, required=True)
    parser.add_argument("--variant", choices=["full", "brief"], required=True)
    parser.add_argument("--runs", type=Path, default=Path("runs"))
    args = parser.parse_args()
    inputs, location = SOURCES[args.source]
    asyncio.run(
        run(
            args.folder,
            f"{args.source}-{args.variant}.jsonl",
            inputs,
            args.runs / location / "frames",
            args.variant == "brief",
        )
    )
