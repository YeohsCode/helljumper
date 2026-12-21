"""Measure cold Codex exec transport on the same tiny no-image task."""

import argparse
import asyncio
import json
import tempfile
import time
from pathlib import Path

from helljumper.harness.codex_stdio import isolated_flags
from helljumper.harness.decision import Config, Planner

from .terra_overhead import RULE, TINY


async def run(log):
    config = Config.read(Path("helljumper.toml"))
    planner = Planner(config)
    if not planner.session or config.model != "gpt-6.1-terra":
        raise ValueError("Terra required")
    with tempfile.TemporaryDirectory(prefix="hj-text-") as work:
        Path(work, "schema.json").write_text(json.dumps(TINY))
        for clean in (False, True, True, False):
            flags = ["--ignore-user-config"] if clean else []
            # With no user config there are no configured servers to override.
            # A server-specific enabled=false alone would create an incomplete entry.
            isolated = isolated_flags()
            if clean:
                isolated = [
                    item
                    for i, item in enumerate(isolated)
                    if not item.startswith("mcp_servers.")
                    and not (
                        item == "-c" and isolated[i + 1].startswith("mcp_servers.")
                    )
                ]
            then = time.monotonic()
            proc = await asyncio.create_subprocess_exec(
                planner.binary,
                "exec",
                "--json",
                "--ephemeral",
                "--sandbox",
                "read-only",
                "--skip-git-repo-check",
                *flags,
                *isolated,
                "--model",
                config.model,
                "-c",
                'model_reasoning_effort="low"',
                "--output-schema",
                "schema.json",
                "-",
                stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.DEVNULL,
                cwd=work,
            )
            try:
                async with asyncio.timeout(config.timeout_s):
                    output, _ = await proc.communicate((RULE + "\n{}").encode())
            finally:
                if proc.returncode is None:
                    proc.kill()
                    await proc.wait()
            if proc.returncode:
                print(
                    json.dumps(
                        {
                            "requested_model": config.model,
                            "ignore_user_config": clean,
                            "error": proc.returncode,
                        }
                    ),
                    file=log,
                    flush=True,
                )
                print("exec failed", clean, proc.returncode, flush=True)
                continue
            events = list(map(json.loads, output.splitlines()))
            (usage,) = [x["usage"] for x in events if x["type"] == "turn.completed"]
            items = [x["item"] for x in events if x["type"] == "item.completed"]
            if any(x["type"] not in ("agent_message", "reasoning") for x in items):
                raise ValueError("Unexpected tool activity")
            (reply,) = [x["text"] for x in items if x["type"] == "agent_message"]
            record = {
                "requested_model": config.model,
                "ignore_user_config": clean,
                "usage": usage,
                "elapsed_ms": round((time.monotonic() - then) * 1000, 2),
                "reply": reply,
            }
            print(json.dumps(record), file=log, flush=True)
            print(record, flush=True)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--out", type=Path, required=True)
    with p.parse_args().out.open("x") as log:
        asyncio.run(run(log))
