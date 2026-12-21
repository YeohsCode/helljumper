"""Check MPS packing against MLX on samples from every real LLM projection."""

import json

import mlx.core as mx
import numpy as np
import torch
from safetensors import safe_open

from helljumper.models.minicpm_int4 import PackedLinear, repack
from helljumper.models.weights import MINICPM, verify


def check():
    path = verify(MINICPM)
    index = json.loads((path / "model.safetensors.index.json").read_bytes())[
        "weight_map"
    ]
    layers = samples = different = 0
    worst = 0.0
    for name in sorted(set(index.values())):
        with safe_open(path / name, framework="pt", device="cpu") as data:
            for k in sorted(data.keys()):
                if not (
                    k.startswith("language_model.model.layers.")
                    and k.endswith(".scales")
                ):
                    continue
                prefix = k.removesuffix("scales")
                # Sample 128 output rows and four consecutive groups, rotating
                # through the matrix. Read only the slices under test.
                rows, cols = data.get_slice(k).get_shape()
                r = 128 * (layers % (rows // 128))
                c = 4 * (layers % (cols // 4))

                def sample(suffix, stride=1, prefix=prefix, r=r, c=c):
                    v = data.get_slice(prefix + suffix)[
                        r : r + 128, c * stride : (c + 4) * stride
                    ]
                    if v.dtype == torch.bfloat16:
                        return mx.array(v.float().numpy()).astype(mx.bfloat16)
                    return mx.array(v.numpy())

                w, s, b = sample("weight", 8), sample("scales"), sample("biases")
                ref = mx.dequantize(w, s, b, group_size=64, bits=4).astype(mx.float32)
                layer = PackedLinear(
                    torch.nn.Linear(256, 128, bias=False, device="meta")
                )
                layer.weight, layer.params = repack(w, s, b)
                out = (
                    layer(torch.eye(256, device="mps", dtype=torch.bfloat16))
                    .T.cpu()
                    .float()
                    .numpy()
                )
                delta = np.abs(out - np.array(ref))
                if not np.isfinite(delta).all():
                    raise ValueError(k)
                worst = max(worst, float(delta.max()))
                different += int(np.count_nonzero(delta))
                samples += delta.size
                layers += 1
    print(
        json.dumps(
            {
                "layers": layers,
                "samples": samples,
                "different": different,
                "max_abs": worst,
            }
        )
    )
    if layers != 252 or different:
        raise ValueError("Check MPS affine conversion")


if __name__ == "__main__":
    check()
