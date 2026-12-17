"""Compare layer samples from two MLX passes over identical frames."""

import argparse
import hashlib
import json
import threading
from importlib.metadata import version

from helljumper.contracts import UserCommand
from helljumper.models.weights import MANIFEST, verify
from helljumper.platforms.macos.memory import require_headroom
from helljumper.streaming.scheduler import ChunkScheduler
from helljumper.streaming.sources import synthetic


def fingerprint(layers):
    import mlx.core as mx
    import numpy as np

    # Sample every layer separately from the start, middle and end of the state.
    h = hashlib.sha256()
    for layer in layers:
        for tensor in layer.state:
            h.update(str(tensor.shape).encode())
            flat = tensor.reshape(-1)
            values = flat[mx.array([0, flat.size // 2, flat.size - 1])].astype(
                mx.float32
            )
            h.update(np.asarray(values).tobytes())
    return h.hexdigest()


def run(engine, count):
    engine.reset()
    s = ChunkScheduler(10, 200)
    command = UserCommand(
        1, "等报价单加载完成，打开供应商 B 的报价。如果出现重试提示，先告诉我"
    )
    for frame in synthetic(duration_ms=count * 200 + 1):
        for chunk in s.push(frame):
            state, raw, m = engine.update(chunk, command, threading.Event())
            yield dict(
                start_ms=chunk.start_ms,
                state=state,
                frames=[f.frame for f in chunk.frames],
                digest=hashlib.sha256(raw.encode()).hexdigest(),
                kv_sample=fingerprint(engine.kv),
                recurrent_sample=fingerprint(engine.recurrent),
                **{
                    k: m[k]
                    for k in (
                        "encoded_frames",
                        "reused_frames",
                        "visual_tokens",
                        "cache_hits",
                        "evictions",
                        "kv_tokens",
                        "pair_seconds",
                        "position",
                        "generated_tokens",
                    )
                },
            )


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--steps", type=int, default=64)
    args = parser.parse_args()
    name = "efficientstream-mlx"
    if args.steps < 1:
        parser.error("steps must be positive")
    require_headroom()
    from helljumper.models.efficientstream_mlx import Engine

    engine = Engine(name, verify(name), 8000)
    reference = list(run(engine, args.steps))
    mismatches = []
    for i, (a, b) in enumerate(zip(reference, run(engine, args.steps), strict=True)):
        different = [k for k in a if a[k] != b[k]]
        if different:
            mismatches.append(i)
        print(
            json.dumps(dict(backend=name, step=i, mismatches=different, **a)),
            flush=True,
        )
    passed = (
        len(reference) == args.steps
        and not mismatches
        and all(r["cache_hits"] == int(i > 0) for i, r in enumerate(reference))
    )
    print(
        json.dumps(
            {
                "backend": name,
                "revision": MANIFEST[name]["revision"],
                "mlx": version("mlx"),
                "mlx_vlm": version("mlx-vlm"),
                "steps": len(reference),
                "mismatches": mismatches,
                "evictions": sum(r["evictions"] for r in reference),
                "cuda_reference": False,
                "repeatable": passed,
            }
        ),
        flush=True,
    )
    if not passed:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
