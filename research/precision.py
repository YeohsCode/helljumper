"""Compare 64 streaming updates across language model precisions."""

import argparse
import json
import threading
import time

from helljumper.cli import percentile
from helljumper.contracts import UserCommand
from helljumper.models.efficientstream_mlx import Engine
from helljumper.models.weights import MANIFEST, verify
from helljumper.streaming.scheduler import ChunkScheduler
from helljumper.streaming.sources import synthetic


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("bits", type=int, choices=(4, 8, 16))
    args = parser.parse_args()
    model = "efficientstream-mlx"
    engine = Engine(model, verify(model), 8000, bits=args.bits)
    scheduler = ChunkScheduler(10, 200)
    command = UserCommand(
        1, "观察供应商 B 的报价是否加载完成。加载状态改变时只报告新的状态文字。"
    )
    elapsed, events = [], []
    evictions = hits = 0
    for frame in synthetic(seed=0, duration_ms=12801):
        for chunk in scheduler.push(frame):
            tic = time.monotonic()
            state, answer, info = engine.update(chunk, command, threading.Event())
            elapsed.append(round((time.monotonic() - tic) * 1000, 2))
            evictions += info["evictions"]
            hits += info["cache_hits"]
            if state not in ("Silence", "Standby"):
                events.append(
                    {"pts_ms": chunk.frames[-1].pts_ms, "state": state, "raw": answer}
                )
    print(
        json.dumps(
            {
                "bits": args.bits,
                "model": model,
                "revision": MANIFEST[model]["revision"],
                "steps": len(elapsed),
                "cache_hits": hits,
                "evictions": evictions,
                "events": events,
                "p50_ms": percentile(elapsed, 0.5),
                "p95_ms": percentile(elapsed, 0.95),
                "update_ms": elapsed,
            },
            ensure_ascii=False,
        )
    )


if __name__ == "__main__":
    main()
