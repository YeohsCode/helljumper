"""Predict screen coordinates from an image and an instruction."""

import json
import re
import unicodedata
from dataclasses import dataclass

from helljumper.contracts import Frame

Point = tuple[float, float]
Box = tuple[float, float, float, float]


@dataclass(frozen=True)
class Region:
    text: str
    box: Box
    confidence: float
    source: str

    @property
    def center(self):
        l, t, r, b = self.box
        return ((l + r) / 2, (t + b) / 2)


@dataclass(frozen=True)
class Prediction:
    point: Point | None
    source: str
    raw: str = ""
    box: Box | None = None


def parse_point(text):
    match = re.fullmatch(
        r"\s*(?:<point>)?\s*[\[(]\s*(\d{1,4})\s*,\s*(\d{1,4})\s*[\])]\s*(?:</point>)?\s*",
        text,
    )
    if not match:
        return None
    x, y = map(int, match.groups())
    return (x / 1000, y / 1000) if max(x, y) <= 1000 else None


def predict(engine, image, instruction):
    question = (
        "在截图中定位以下操作的点击目标。只输出中心点坐标 [x,y]，"
        "左上角为 [0,0]，右下角为 [1000,1000]，使用整数。不确定时输出 null。\n"
        + instruction
    )
    raw = engine.final_question(question, limit=40, current_frame=Frame(0, 0, image))
    return Prediction(parse_point(raw), "model", raw)


def normalized(text):
    return "".join(
        c for c in unicodedata.normalize("NFKC", text).casefold() if c.isalnum()
    )


def match_label(regions, instruction):
    """Accept one unambiguous full label or a quoted name inside a longer label."""
    quotes = re.findall(r'[“「"‘《](.+?)[”」"’》]', instruction)
    phrase = normalized(instruction)
    targets = [normalized(q) for q in quotes]
    ranked = []
    for region in regions:
        name = normalized(region.text)
        if not name or region.confidence < 0.5:
            continue
        if name == phrase or name in targets:
            score = (3, len(name))
        elif len(name) >= 2 and name in phrase:
            score = (2, len(name))
        elif any(len(q) >= 2 and q in name for q in targets):
            score = (1, -len(name))
        else:
            continue
        ranked.append((score, region))
    if not ranked:
        return None
    best = max(s for s, _ in ranked)
    winners = [r for s, r in ranked if s == best]
    return winners[0] if len(winners) == 1 else None


def assisted(engine, image, instruction, regions):
    exact = match_label(regions, instruction)
    if exact:
        return Prediction(exact.center, exact.source, box=exact.box)
    # Select a visible name before using its exact native-resolution box.
    candidates = [r for r in regions if r.confidence >= 0.5 and normalized(r.text)]
    if candidates:
        names = list(dict.fromkeys(r.text for r in candidates))
        if len(names) > 100:
            names = sorted(
                names,
                key=lambda n: -len(set(normalized(n)) & set(normalized(instruction))),
            )[:100]
        question = (
            "请从下列屏幕文字中选出与操作直接对应的控件名称。只输出一个原文名称。"
            "没有匹配的文字时输出 null。\n操作："
            + instruction
            + "\n可选文字："
            + json.dumps(names, ensure_ascii=False)
        )
        raw = engine.final_question(
            question, limit=32, current_frame=Frame(0, 0, image)
        )
        chosen = [
            r
            for r in candidates
            if r.text in names and normalized(r.text) == normalized(raw)
        ]
        if len(chosen) == 1:
            return Prediction(
                chosen[0].center, "model+" + chosen[0].source, raw, chosen[0].box
            )
    return predict(engine, image, instruction)
