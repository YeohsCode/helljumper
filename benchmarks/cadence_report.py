"""Summarize completed BF16 cadence trials and expose missing runs."""

import argparse
import json
from pathlib import Path

if __package__:
    from .cadence import MATRIX
else:
    from cadence import MATRIX


def report(directory):
    lines = [
        "# 动态画面长测",
        "",
        "BF16，逐帧编码。每轮预热 60 秒，计时 600 秒。时间单位为毫秒。",
        "",
        "| FPS | 片长 | 轮次 | 更新 P95 | 丢片率 | 排队 P95 前半 | 排队 P95 后半 | 新编码帧 | 复用帧 | 最长生成耗时 |",
        "|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    completed = 0
    five_hz = []
    for fps, ms in MATRIX:
        for repeat in range(3):
            path = directory / f"full-animated-encode-16-{fps}-{ms}-{repeat}.json"
            if not path.exists():
                continue
            r = json.loads(path.read_text())
            fields = (
                "fps",
                "chunk_ms",
                "repeat",
                "bits",
                "warmup_s",
                "duration_s",
                "source",
                "reuse_visual",
                "reused_frames",
            )
            if (
                tuple(r[k] for k in fields)
                != (fps, ms, repeat, 16, 60, 600, "animated", False, 0)
                or r["updates"] + r["dropped"] != 600000 // ms
            ):
                raise ValueError(f"Unexpected protocol in {path}")
            completed += 1
            if (fps, ms) == (10, 200):
                five_hz.append(r)
            peak = max(r["generation_updates_ms"], default=0)
            lines.append(
                f"| {fps} | {ms} | [{repeat + 1}]({path.name}) | {r['p95_ms']} | {r['drop_fraction']:.2%} | {r['queue_first_half_p95_ms']} | {r['queue_second_half_p95_ms']} | {r['encoded_frames']} | {r['reused_frames']} | {peak or '—'} |"
            )
    overview = [f"已完成 **{completed}/{3 * len(MATRIX)}** 轮。", ""]
    if five_hz:
        within = sum(r["p95_ms"] <= 200 for r in five_hz)
        low_drop = sum(
            100 * r["dropped"] < r["dropped"] + r["updates"] for r in five_hz
        )
        overview.extend(
            [
                (
                    f"**5 Hz 更新**的三轮实验已完成 {len(five_hz)} 轮。"
                    f"其中 {within} 轮更新 P95 ≤ 200 ms，{low_drop} 轮丢片率低于 1%。"
                    f"共编码 {sum(r['encoded_frames'] for r in five_hz)} 帧，"
                    f"完成 {sum(r['updates'] for r in five_hz)} 次更新。"
                ),
                "",
                "排队耗时按前后各五分钟分别统计。最长生成耗时只计生成多个 token 的更新，表中的横线表示该轮没有这类回复。",
                "",
            ]
        )
    lines[2:2] = overview
    target = directory / "README.md"
    target.with_suffix(".tmp").write_text("\n".join(lines) + "\n")
    target.with_suffix(".tmp").replace(target)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("directory", type=Path)
    report(p.parse_args().directory)
