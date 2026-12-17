"""Compare the local single-frame input path to the installed Qwen processors."""

import hashlib
import json
from types import SimpleNamespace

import mlx.core as mx
import numpy as np
from jinja2 import Template
from mlx_vlm.models.qwen3_5.language import LanguageModel
from tokenizers import Tokenizer
from transformers.models.qwen2_vl.image_processing_pil_qwen2_vl import (
    Qwen2VLImageProcessorPil,
)

from helljumper.contracts import Frame
from helljumper.models.efficientstream_mlx import Engine, patches
from helljumper.models.temporal import positions, resize_grid
from helljumper.models.weights import directory
from helljumper.streaming.sources import quote_image, quote_layout


def main():
    mx.set_default_device(mx.cpu)
    root = directory("qwen-frame")
    cfg = json.loads(
        (root / "config.json").read_text(),
        object_hook=lambda raw: SimpleNamespace(**raw),
    )
    params = json.loads((root / "preprocessor_config.json").read_text())
    processor = Qwen2VLImageProcessorPil(**params)
    tok = Tokenizer.from_file(str(root / "tokenizer.json"))
    rows = quote_layout(0)[2]
    hashes = []
    for state in ("loading", "ready", "retry"):
        image = quote_image(rows, state)
        frame = Frame(0, 0, image)
        h, w = resize_grid(*image.size)
        data = np.asarray(patches([frame, frame], h, w))
        ref = processor(images=[image], return_tensors="np")
        grid = ref["image_grid_thw"].tolist()
        assert grid == [[1, 2 * h, 2 * w]]
        np.testing.assert_allclose(data, ref["pixel_values"], rtol=0, atol=1e-6)
        hashes.append(hashlib.sha256(data.tobytes()).hexdigest())
    assert len(set(hashes)) == 3
    system = "读取页面状态"
    user = "请报告当前页面的加载状态。"
    template = Template((root / "chat_template.jinja").read_text())
    prompt = template.render(
        messages=[
            {"role": "system", "content": system},
            {
                "role": "user",
                "content": [{"type": "image"}, {"type": "text", "text": "\n" + user}],
            },
        ],
        add_generation_prompt=True,
        enable_thinking=False,
    )
    pad = "<|image_pad|>"
    block = "<|vision_start|>" + pad * (w * h) + "<|vision_end|>"
    local = Engine.prompt(
        SimpleNamespace(streaming=False), block, None, None, user, stream_system=system
    )
    assert local == prompt.replace(pad, pad * (w * h))
    ids = tok.encode(local, add_special_tokens=False).ids
    assert ids.count(cfg.image_token_id) == w * h
    coords, _ = positions(ids, cfg.image_token_id, h, w, 1, 0)
    ref_pos, _ = LanguageModel.get_rope_index(
        SimpleNamespace(config=cfg), mx.array([ids]), image_grid_thw=mx.array(grid)
    )
    np.testing.assert_array_equal(np.array(coords), np.array(ref_pos)[:, 0, :])
    print(
        json.dumps(
            {
                "patches_sha256": hashes,
                "image_tokens": w * h,
                "matching_template": True,
                "matching_position_ids": True,
                "pixel_tolerance": 1e-6,
            },
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
