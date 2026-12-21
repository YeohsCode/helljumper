"""Run upstream Model.second and Model.forward on CPU using the same MLX trial questions."""

import argparse
import hashlib
import json
from importlib.metadata import version
from pathlib import Path

import torch
from PIL import Image
from streaming_qwen import model

from helljumper.models.weights import MANIFEST, verify
from helljumper.platforms.macos.memory import require_headroom

NAME = "efficientstream-mlx"
SYSTEM = (
    "Report visible changes in this stream. Emit </Silence> alone "
    "when nothing is ready. Start observations with </Observe> and summaries with "
    "</Summary>. Give timestamps in seconds. Never predict future frames. "
    "Report visible labels and colors. A button label does not indicate a completed action."
    "\nObserve this task without acting: Observe the visible interface without predicting future actions."
)


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def answer(m, cache, pos, question):
    prompt = f"<|im_start|>user\n{question}<|im_end|>\n<|im_start|>assistant\n"
    cache = model.fork(cache)
    logits, pos = m.forward(m.ids(prompt), cache, pos)
    logits[m.blocked] = -torch.inf
    result = []
    while len(result) < 96:
        token = int(logits.argmax())
        if token in m.eos:
            break
        result.append(token)
        logits, pos = m.forward([token], cache, pos)
    return {
        "text": m.decode(result).removeprefix("</Response>").strip(),
        "ids": result,
        "complete": len(result) < 96,
    }


@torch.inference_mode()
def run(args, out):
    torch.set_num_threads(4)
    meta, *records = map(json.loads, args.matrix.read_text().splitlines())
    cfg = meta["config"]
    if (
        cfg["bits"] != 16
        or cfg["history"] != 1
        or cfg["pixels"] != 230400
        or meta["provenance"]["checkpoint"] != MANIFEST[NAME]
    ):
        raise ValueError("Expected the matching BF16 single-update run")
    require_headroom()
    m = model.Model(str(verify(NAME)), "sdpa")
    if m.device != "cpu":
        raise ValueError("Use the CPU copy of the upstream model")

    def emit(**data):
        print(json.dumps(data, ensure_ascii=False), file=out, flush=True)

    emit(
        matrix_sha256=digest(args.matrix),
        model_sha256=digest(Path(model.__file__)),
        checkpoint=MANIFEST[NAME],
        system=SYSTEM,
        script_sha256=digest(Path(__file__)),
        versions={k: version(k) for k in ("torch", "torchvision", "transformers")},
    )
    for row in records:
        require_headroom(reserve=0)
        source = row["source"]
        path = Path(cfg["frames"]) / source["path"]
        if digest(path) != source["sha256"]:
            raise ValueError("Source changed")
        t = source["ms"] / 1000
        with Image.open(path) as img:
            sec = m.second([img], [t], int(t), cfg["pixels"])
        # Preserve the exact labelled timestamps from the MLX run.
        visual = (
            sec.visual[: sec.visual.rindex("<")]
            + f"<{t:.1f}-{(source['ms'] + 1) / 1000:.1f} seconds>"
        )
        cache = m.new_cache()
        system = m.ids(f"<|im_start|>system\n{SYSTEM}<|im_end|>")
        _, pos = m.forward(system, cache, 0)
        ids = m.ids(f"\n<|im_start|>user\n{visual}<|im_end|>\n<|im_start|>assistant\n")
        logits, pos = m.forward(ids, cache, pos, sec.grids, sec.feats)
        native = int(logits.argmax())
        if native != m.silence:
            emit(
                source=source, native=m.decode([native]), status="different_first_token"
            )
            continue
        _, pos = m.forward([native] + m.ids("<|im_end|>\n"), cache, pos)
        results = {
            k: answer(m, cache, pos, meta["questions"][k]) for k in row["answers"]
        }
        emit(
            source=source,
            native=m.decode([native]),
            answers=results,
            grids=sec.grids,
            anchor=len(system),
        )
        print(path.name, {k: r["text"][:45] for k, r in results.items()}, flush=True)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("matrix", type=Path)
    p.add_argument("--out", type=Path, required=True)
    args = p.parse_args()
    with args.out.open("x") as output:
        run(args, output)
