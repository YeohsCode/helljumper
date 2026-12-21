"""Measure text-input deltas on independent real Terra sessions. No image or action."""

import argparse
import asyncio
import json
import time
from pathlib import Path

from helljumper.harness.decision import Config, Planner

from .terra_prompt_probe import TimedSession

BASE = Path("benchmarks/integration/terra-prompt-2026-12-21/terra.jsonl")
TINY = {
    "type": "object",
    "properties": {"seen": {"type": "boolean"}},
    "required": ["seen"],
    "additionalProperties": False,
}
RULE = "Report whether an image is provided. No tools or actions."


class Probe(TimedSession):
    overrides = None

    async def request(self, method, params):
        if method == "thread/start" and self.overrides:
            params = {**params, "config": self.overrides}
        return await super().request(method, params)


async def measure(log):
    cfg = Config.read(Path("helljumper.toml"))
    planner = Planner(cfg)
    if not planner.session or cfg.model != "gpt-6.1-terra":
        raise ValueError("Terra stdio required")
    session = Probe(planner.binary, cfg.model)
    session.timings = {}
    base = json.loads(BASE.read_text().splitlines()[0])
    try:
        await session.start()
        info = await session.request("skills/list", {"cwds": [session.temp.name]})
        skills = [s for entry in info["data"] for s in entry["skills"] if s["enabled"]]
        off = {
            "skills": {
                "config": [{"path": s["path"], "enabled": False} for s in skills]
            }
        }
        lean = {
            **off,
            "features": {
                key: False
                for key in (
                    "goals",
                    "image_generation",
                    "tool_suggest",
                    "sleep_tool",
                    "unified_exec",
                )
            },
        }
        print(
            json.dumps(
                {
                    "kind": "config",
                    "skills": len(skills),
                    "description_chars": sum(len(s["description"]) for s in skills),
                    "tiny": TINY,
                    "rules": RULE,
                }
            ),
            file=log,
            flush=True,
        )
        for label, rules, ctx, schema, overrides in [
            ("original", base["rules"]["A"], base["context"], base["schema"], None),
            ("short_rules", RULE, base["context"], base["schema"], None),
            ("short_context", RULE, {}, base["schema"], None),
            ("minimal", RULE, {}, TINY, None),
            ("no_schema", RULE, {}, None, None),
            ("minimal_no_skills", RULE, {}, TINY, off),
            (
                "original_no_skills",
                base["rules"]["A"],
                base["context"],
                base["schema"],
                off,
            ),
            ("minimal_lean", RULE, {}, TINY, lean),
            (
                "original_lean",
                base["rules"]["A"],
                base["context"],
                base["schema"],
                lean,
            ),
            (
                "original_repeat",
                base["rules"]["A"],
                base["context"],
                base["schema"],
                None,
            ),
        ]:
            session.timings = {}
            session.overrides = overrides
            session.begin = time.monotonic()
            async with asyncio.timeout(cfg.timeout_s):
                raw = await session.complete(ctx, rules, schema, session_key=label)
            elapsed = round((time.monotonic() - session.begin) * 1000, 2)
            result = {
                "kind": "result",
                "label": label,
                "elapsed_ms": elapsed,
                "timings_ms": session.timings,
                "model": session.last_call["reported_model"],
                "usage": session.usage,
                "reply": raw,
            }
            print(json.dumps(result), file=log, flush=True)
            print(label, session.usage["inputTokens"], elapsed, flush=True)
    finally:
        await session.close()


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--out", type=Path, required=True)
    with p.parse_args().out.open("x") as log:
        asyncio.run(measure(log))
