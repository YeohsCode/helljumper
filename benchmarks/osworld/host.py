"""Stream OSWorld frames and apply validated actions to the guest desktop."""

import argparse
import asyncio
import hashlib
import io
import json
import os
import re
import sys
import time
from collections import deque
from pathlib import Path

from PIL import Image

from helljumper.provenance import execution_manifest

if __package__:
    from .local_site import forward_site, local_site
    from .prepare import (
        DEFAULT,
        RELEASE,
        assets_dir,
        digest,
        inputs,
        verify_streaming_assets,
        verify_tasks,
    )
else:
    from local_site import forward_site, local_site
    from prepare import (
        DEFAULT,
        RELEASE,
        assets_dir,
        digest,
        inputs,
        verify_streaming_assets,
        verify_tasks,
    )

SIZE = (1920, 1080)
FPS = 4
MAX_AGE = 1.5


KEYS = (
    set("abcdefghijklmnopqrstuvwxyz0123456789")
    | {
        "enter",
        "tab",
        "backspace",
        "delete",
        "space",
        "esc",
        "escape",
        "home",
        "end",
        "left",
        "right",
        "up",
        "down",
        "pageup",
        "pagedown",
        "insert",
    }
    | {f"f{i}" for i in range(1, 13)}
)
MODIFIERS = {"ctrl", "alt", "shift", "win"}
POINTER = {"CLICK", "RIGHT_CLICK", "DOUBLE_CLICK", "DRAG"}


def action(text):
    if not isinstance(text, str):
        return None
    if text == "DONE":
        return "DONE"
    if text in ("SCROLL UP", "SCROLL DOWN"):
        return {"action_type": "SCROLL", "dy": 3 if text == "SCROLL UP" else -3}
    verb, _, value = text.partition(" ")
    if (
        verb == "TYPE"
        and 0 < len(value) <= 512
        and value.isascii()
        and value.isprintable()
    ):
        return {"action_type": "TYPING", "text": value}
    if verb == "PRESS" and value.lower() in KEYS:
        return {"action_type": "PRESS", "key": value.lower()}
    if verb == "HOTKEY":
        keys = value.lower().split("+")
        if (
            2 <= len(keys) <= 4
            and keys[-1] in KEYS
            and set(keys[:-1]) <= MODIFIERS
            and len(set(keys)) == len(keys)
        ):
            return {"action_type": "HOTKEY", "keys": keys}
    if verb in POINTER:
        parts = value.split()
        if len(parts) != (4 if verb == "DRAG" else 2) or not all(
            re.fullmatch(r"[0-9]{1,4}", v) and int(v) <= 1000 for v in parts
        ):
            return None
        coords = [round(int(v) * (SIZE[i % 2] - 1) / 1000) for i, v in enumerate(parts)]
        result = {"action_type": verb, "x": coords[0], "y": coords[1]}
        if verb == "DRAG":
            result.update(end_x=coords[2], end_y=coords[3])
        return result
    return None


def invalid_format(text):
    """Describe rejected proposals without storing screen text or typed data."""
    if not isinstance(text, str) or not text.strip():
        return "empty_or_nontext"
    if text.lower() in {"none", "null", "noop", "no_op", "no action"}:
        return "no_action_literal"
    if text.startswith("</"):
        return "stream_tag"
    if text.startswith(("{", "[", "```")):
        return "structured_output"
    verb, _, args = text.partition(" ")
    if verb in POINTER:
        parts = args.split()
        if len(parts) != (4 if verb == "DRAG" else 2):
            return "coordinate_count"
        if not all(re.fullmatch(r"[0-9]+", part) for part in parts):
            return "coordinate_syntax"
        return "coordinate_range_or_width"
    if verb in {"TYPE", "HOTKEY", "PRESS", "SCROLL", "WAIT", "DONE"}:
        return "invalid_arguments"
    if verb.upper() in POINTER | {"TYPE", "HOTKEY", "PRESS", "SCROLL", "WAIT", "DONE"}:
        return "verb_case"
    return "unrecognized_syntax"


def steps_for(proposal):
    if isinstance(proposal, dict) and proposal["action_type"] == "DRAG":
        return [
            {"action_type": "MOVE_TO", "x": proposal["x"], "y": proposal["y"]},
            {"action_type": "DRAG_TO", "x": proposal["end_x"], "y": proposal["end_y"]},
        ]
    return [proposal]


def unchanged(proposal, old, new):
    if proposal == "DONE" or proposal["action_type"] not in POINTER:
        return True
    if old == new:
        return True
    from PIL import ImageChops

    points = [(proposal["x"], proposal["y"])]
    if proposal["action_type"] == "DRAG":
        points.append((proposal["end_x"], proposal["end_y"]))
    with Image.open(io.BytesIO(old)) as a, Image.open(io.BytesIO(new)) as b:
        if a.size != b.size:
            return False
        for x, y in points:
            region = (
                max(x - 32, 0),
                max(y - 24, 0),
                min(x + 32, a.width),
                min(y + 24, a.height),
            )
            diff = ImageChops.difference(
                a.crop(region).convert("RGB"), b.crop(region).convert("RGB")
            )
            channels = diff.split()
            peak = ImageChops.lighter(
                ImageChops.lighter(channels[0], channels[1]), channels[2]
            )
            if sum(peak.histogram()[25:]) > peak.width * peak.height * 0.02:
                return False
    return True


def send(pipe, message, data=b""):
    pipe.write(json.dumps(message).encode() + b"\n" + data)
    pipe.flush()


async def read(reader):
    line = await reader.readline()
    if not line:
        raise EOFError("Agent disconnected")
    return json.loads(line)


async def play(
    env, reader, pipe, generation, budget, trace, stream=None, frame_dir=None
):
    frames = deque(maxlen=8)
    count = responses = steps = acknowledged = 0
    ack_status = ""
    start = time.monotonic()
    deadline = start + budget["seconds"]
    send(
        pipe,
        {"kind": "begin", "generation": generation, "instruction": env.instruction},
    )
    if await asyncio.wait_for(read(reader), 20) != {"ready": True}:
        raise ValueError("Expected ready")
    stop = asyncio.Event()
    if frame_dir:
        frame_dir.mkdir(mode=0o700)

    async def capture():
        nonlocal count
        last_frame = time.monotonic()
        while not stop.is_set():
            ack, status = acknowledged, ack_status
            tick = time.monotonic()
            capture_started_ns = time.monotonic_ns()
            if stream is None:
                data = await asyncio.to_thread(env.controller.get_screenshot)
            else:
                packet = await asyncio.to_thread(stream.recv_event, timeout=1)
                if stop.is_set():
                    break
                if not packet or packet["type"] != "frame":
                    if time.monotonic() - last_frame >= 15:
                        raise RuntimeError("No desktop frame for 15 seconds")
                    if not packet:
                        continue
                if packet["type"] in {
                    "stream_error",
                    "error",
                    "session_closed",
                }:
                    raise RuntimeError("Desktop stream interrupted")
                if packet["type"] != "frame":
                    continue
                tick = time.monotonic()
                last_frame = tick
                data = packet["data"]
            capture_completed_ns = time.monotonic_ns()
            # PTS denotes received pixels, not the start of a potentially slow
            # screenshot request. Preserve both bounds for latency analysis.
            tick = time.monotonic()
            if stop.is_set():
                break
            if not data:
                raise RuntimeError("Missing guest frame")
            with Image.open(io.BytesIO(data)) as image:
                if image.size != SIZE:
                    raise ValueError("Guest desktop has unexpected size")
            count += 1
            if frames:
                gap = tick - frames[-1][1]
                if gap > 2 / FPS:
                    trace.write(
                        json.dumps(
                            {"frame": count, "arrival_gap_ms": round(gap * 1000)}
                        )
                        + "\n"
                    )
            frames.append((count, tick, data))
            header = {
                "kind": "frame",
                "capture_started_ns": capture_started_ns,
                "capture_completed_ns": capture_completed_ns,
                "ack": ack,
                "status": status,
                "frame": count,
                "ms": round((tick - start) * 1000),
                "bytes": len(data),
            }
            if frame_dir:
                name = f"{count:06}.png"
                (frame_dir / name).write_bytes(data)
                with (frame_dir / "frames.jsonl").open("a") as manifest:
                    manifest.write(
                        json.dumps(
                            {
                                **header,
                                "path": name,
                                "sha256": hashlib.sha256(data).hexdigest(),
                            }
                        )
                        + "\n"
                    )
            await asyncio.to_thread(send, pipe, header, data)
            if stream is None:
                await asyncio.sleep(max(0, tick + 1 / FPS - time.monotonic()))

    async def interact():
        nonlocal responses, steps, acknowledged, ack_status
        after = start
        last = 0
        while steps < budget["steps"] and time.monotonic() < deadline:
            try:
                msg = await asyncio.wait_for(read(reader), deadline - time.monotonic())
            except TimeoutError:
                break
            if msg["generation"] != generation:
                raise ValueError("Stale generation")
            number = msg["frame"]
            if type(number) is not int or not last < number <= count:
                raise ValueError("Invalid frame reference")
            if msg.get("kind") == "decision_limit":
                return "decision_limit"
            last = number
            responses += 1

            def reject(reason, number=number, **details):
                nonlocal acknowledged, ack_status
                ack_status = reason
                acknowledged = number
                trace.write(
                    json.dumps(
                        {
                            "frame": number,
                            "rejected": reason,
                            "at_s": time.monotonic() - start,
                            **details,
                        }
                    )
                    + "\n"
                )

            proposal_received_ns = time.monotonic_ns()
            proposed = action(msg["proposal"])
            if proposed is None:
                if msg["proposal"] == "WAIT":
                    reject("wait")
                else:
                    reject("invalid_action", error=invalid_format(msg["proposal"]))
                continue
            original = next((f for f in frames if f[0] == number), None)
            if (
                not original
                or original[1] < after
                or time.monotonic() - original[1] > MAX_AGE
            ):
                reject("stale_frame")
                continue
            if isinstance(proposed, dict) and proposed["action_type"] in POINTER:
                fresh = await asyncio.to_thread(env.controller.get_screenshot)
                if not fresh:
                    raise RuntimeError("Missing action confirmation frame")
                if not unchanged(proposed, original[2], fresh):
                    reject("target_changed")
                    continue
            issued = time.monotonic()
            step_started_ns = time.monotonic_ns()
            if issued >= deadline or issued - original[1] > MAX_AGE:
                reject("expired")
                continue
            operations = steps_for(proposed)
            if steps + len(operations) > budget["steps"]:
                reject("step_limit")
                return "step_limit"
            for op in operations:
                if time.monotonic() >= deadline:
                    return "time_limit"
                if reader.at_eof():
                    raise EOFError("Agent disconnected")
                _, _, done, _ = await asyncio.to_thread(env.step, op, 0)
                steps += 1
                if done:
                    break
            acknowledged = number
            ack_status = "executed"
            after = time.monotonic()
            logged = proposed
            if isinstance(proposed, dict) and proposed["action_type"] == "TYPING":
                logged = {"action_type": "TYPING", "length": len(proposed["text"])}
            trace.write(
                json.dumps(
                    {
                        "frame": number,
                        "proposal_received_ns": proposal_received_ns,
                        "step_started_ns": step_started_ns,
                        "step_returned_ns": time.monotonic_ns(),
                        "guest_input_processed_ns": None,
                        "issued_s": issued - start,
                        "returned_s": after - start,
                        "action": logged,
                    }
                )
                + "\n"
            )
            if done and after <= deadline:
                return "done"
        return "time_limit" if time.monotonic() >= deadline else "step_limit"

    async with asyncio.TaskGroup() as group:
        group.create_task(capture())
        try:
            reason = await interact()
            elapsed = time.monotonic() - start
        finally:
            stop.set()
    send(pipe, {"kind": "stop"})
    async with asyncio.timeout(30):
        while await read(reader) != {"stopped": True}:
            pass  # discard responses in flight before the stop acknowledgement
    if not responses:
        raise RuntimeError("No stream responses. Episode cannot be scored.")
    return {
        "elapsed_s": elapsed,
        "termination": reason,
        "frames": count,
        "responses": responses,
        "steps": steps,
    }


async def run(args, pipe):
    code_provenance = execution_manifest(Path(__file__).resolve().parents[2])
    root = args.root.resolve()
    release, tasks = inputs(root, "streaming")
    if args.task:
        if args.task not in tasks:
            raise ValueError("Task is outside the pinned streaming group")
        tasks = {args.task: tasks[args.task]}
    verify_tasks(root, tasks)
    folder = assets_dir(root)
    verify_streaming_assets(root, tasks)
    image = release["provider_images"]["docker"]["ubuntu"]
    disk = root / "docker_vm_data" / image["artifact_path"].removesuffix(".zip")
    if disk.with_suffix(".sha256").read_text().strip() != digest(disk):
        raise ValueError("VM image changed")
    out = args.out.resolve()
    out.mkdir(parents=True, exist_ok=False)
    os.environ["OSWORLD_FILE_BASE_URL"] = str(folder)
    runtime = args.runtime.resolve() if args.runtime else None
    os.chdir(root)
    sys.path.insert(0, str(root))
    if runtime:
        sys.path.insert(0, str(runtime))
    from desktop_env import desktop_env as env_module
    from task_loader import load_task_from_file

    if sys.platform == "darwin":
        if __package__:
            from .docker_boot import check_frame, configure_mac_provider
        else:
            from docker_boot import check_frame, configure_mac_provider
        if args.provider == "mac-qemu":
            from benchmarks.osworld.native_qemu import configure_native_provider

            configure_native_provider(env_module, out / "native")
        else:
            configure_mac_provider(
                env_module,
                image["runtime_image"],
                use_display=args.capture == "display",
            )

    class LocalDesktop(env_module.DesktopEnv):
        def _start_emulator(self):
            # reset() replaces both controllers on every setup retry.
            super()._start_emulator()
            try:
                if hasattr(self.provider, "assert_alive"):
                    self.setup_controller.assert_guest_alive = (
                        self.provider.assert_alive
                    )
                if args.capture == "display":
                    self.controller.get_screenshot = (
                        self.provider.display.get_screenshot
                    )
                if args.local_site_port:
                    forward_site(
                        self,
                        args.task,
                        args.local_site_port,
                        native=args.provider == "mac-qemu",
                    )
            except BaseException:
                self.close()
                raise

    reader = asyncio.StreamReader()
    await asyncio.get_running_loop().connect_read_pipe(
        lambda: asyncio.StreamReaderProtocol(reader), sys.stdin.buffer
    )
    send(pipe, {"kind": "hello", "protocol": 1})
    hello = await read(reader)
    system = hello["system"]
    interface = hello.get("interface", "direct")
    report = {
        "system": system,
        "release": RELEASE,
        "episodes": [],
        "host_provenance": code_provenance,
        "agent_provenance": hello.get("provenance"),
        "runtime_code_sha256": {
            str(p.relative_to(runtime)): digest(p)
            for p in sorted(runtime.rglob("*.py"))
        }
        if runtime
        else None,
        "task_sha256": tasks,
        "evaluator_sha256": {
            str(p.relative_to(root)): digest(p)
            for p in sorted((root / "desktop_env/evaluators").rglob("*.py"))
        },
    }
    budget = {"steps": args.steps, "seconds": args.seconds}
    if hello.get("decision_calls") is not None:
        calls = hello["decision_calls"]
        if type(calls) is not int or calls < 2:
            raise ValueError("Invalid planner call budget")
        budget["decision_calls"] = calls
    for generation, key in enumerate(tasks, 1):
        task = load_task_from_file(f"evaluation_examples/task_class/task_{key}.py")
        if task.get("user_simulator") or callable(getattr(task, "get_phases", None)):
            raise ValueError(f"{key} needs an additional interaction protocol")
        path = out / key
        path.mkdir()
        env = LocalDesktop(
            provider_name="docker",
            path_to_vm=str(disk),
            headless=True,
            action_space="computer_13",
            screen_size=SIZE,
            require_a11y_tree=False,
            require_terminal=False,
            cache_dir=str(path / "cache"),
            volume_size=task.get("volume_size"),
        )
        phase = "setup"
        try:
            await asyncio.to_thread(env.reset, task_config=task)
            if not env.instruction:
                raise ValueError("Missing task instruction")
            if args.record_frames:
                (path / "initial.png").write_bytes(
                    await asyncio.to_thread(env.controller.get_screenshot)
                )
            if args.memory_settle_seconds:
                from helljumper.platforms.macos.memory import snapshot

                deadline = time.monotonic() + args.memory_settle_seconds
                stable = None
                samples = []
                while True:
                    memory = await asyncio.to_thread(snapshot)
                    now = time.monotonic()
                    samples.append({"monotonic": now, **memory.__dict__})
                    (path / "memory-readiness.json").write_text(
                        json.dumps(samples, indent=2) + "\n"
                    )
                    if memory.allows(reserve=0):
                        stable = now if stable is None else stable
                        if now - stable >= 5:
                            break
                    else:
                        stable = None
                    if now >= deadline:
                        raise RuntimeError(
                            "Memory did not meet the unchanged inference guard for five seconds before episode"
                        )
                    await asyncio.sleep(1)
            if sys.platform == "darwin" and args.capture == "display":
                # Setup can outlast the guest idle timer even after a valid boot.
                # Reject an inactive display before spending any planner calls.
                check_frame(await asyncio.to_thread(env.controller.get_screenshot))
            with (path / "actions.jsonl").open("x", buffering=1) as trace:
                phase = "episode"
                frame_dir = path / "frames" if args.record_frames else None
                if args.capture == "websocket":
                    with env.controller.open_stream(
                        fps=FPS, image_format="png", queue_size=1
                    ) as stream:
                        row = await play(
                            env,
                            reader,
                            pipe,
                            generation,
                            budget,
                            trace,
                            stream,
                            frame_dir,
                        )
                else:
                    row = await play(
                        env,
                        reader,
                        pipe,
                        generation,
                        budget,
                        trace,
                        frame_dir=frame_dir,
                    )
            phase = "evaluation"
            result = await asyncio.to_thread(env.evaluate)
            score = float(result["score"] if isinstance(result, dict) else result)
            if not 0 <= score <= 1:
                raise ValueError("Invalid evaluator score")
            (path / "result.txt").write_text(f"{score}\n")
            if isinstance(result, dict):
                (path / "result.json").write_text(
                    json.dumps(result, indent=2, ensure_ascii=False, default=str)
                )
            timeout = row["termination"] != "done"
            row.update(
                task_id=key,
                snapshot=image["artifact_sha256"],
                instruction_sha256=hashlib.sha256(env.instruction.encode()).hexdigest(),
                environment={
                    "runtime": env.provider.display.identity
                    if args.provider == "mac-qemu"
                    else image["runtime_image"],
                    "provider_mode": "mac-native-qemu-tcg"
                    if args.provider == "mac-qemu"
                    else "mac-docker-tcg"
                    if sys.platform == "darwin"
                    else "upstream-docker",
                    "size": SIZE,
                    "fps_target": FPS,
                    "capture": args.capture,
                    "web": os.getenv("WEBSITE_HOST_SUFFIX"),
                    "host": args.environment,
                    "interface": interface,
                },
                permissions=[
                    "pixels",
                    "click",
                    "double_click",
                    "right_click",
                    "drag",
                    "typing_ascii",
                    "press",
                    "hotkey",
                    "vertical_scroll",
                    "done",
                ],
                budget=budget,
                status="timeout" if timeout else "evaluated",
                score=score,
                completed=not timeout and score == 1.0,
                completion_rule="full_score_within_budget",
            )
            report["episodes"].append(row)
            temp = out / "run.tmp"
            temp.write_text(json.dumps(report, indent=2) + "\n")
            temp.replace(out / "run.json")
        except BaseException as error:
            failure = {
                "status": "environment_or_agent_failure",
                "phase": phase,
                "task_id": key,
                "score": None,
                "error": f"{type(error).__name__}: {error}",
                "provider": args.provider,
            }
            (path / "failure.json").write_text(json.dumps(failure, indent=2) + "\n")
            report["episodes"].append(failure)
            (out / "run.json").write_text(json.dumps(report, indent=2) + "\n")
            raise
        finally:
            env.close()
    send(pipe, {"kind": "end"})


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", type=Path, default=DEFAULT)
    parser.add_argument("--local-site-port", type=int)
    parser.add_argument("--task", help="Run a single pinned streaming task")
    parser.add_argument("--runtime", type=Path, help="Local desktop_env import overlay")
    parser.add_argument("--provider", choices=("docker", "mac-qemu"), default="docker")
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument(
        "--environment", required=True, help="Stable host and network profile ID"
    )
    parser.add_argument(
        "--capture", choices=("websocket", "poll", "display"), default="websocket"
    )
    parser.add_argument("--steps", type=int, default=200)
    parser.add_argument("--seconds", type=int, default=900)
    parser.add_argument(
        "--record-frames",
        action="store_true",
        help="Save actual received guest frames and their timing/checksums locally",
    )
    parser.add_argument(
        "--memory-settle-seconds",
        type=int,
        default=0,
        help="Bounded pre-episode wait for five seconds under the unchanged macOS memory guard",
    )
    args = parser.parse_args()
    if args.provider == "mac-qemu" and sys.platform != "darwin":
        parser.error("mac-qemu requires macOS")
    if args.memory_settle_seconds < 0 or (
        args.memory_settle_seconds and sys.platform != "darwin"
    ):
        parser.error("Memory readiness wait requires macOS and a nonnegative limit")
    if args.capture == "display" and sys.platform != "darwin":
        parser.error("Display capture requires the local macOS Docker provider")
    if min(args.seconds, args.steps) <= 0:
        parser.error("Budgets must be positive")
    # Keep stdout private even when upstream libraries log to stdout.
    with os.fdopen(os.dup(1), "wb") as pipe:
        os.dup2(2, 1)
        if args.local_site_port is not None:
            if sys.platform != "darwin":
                parser.error("Local site forwarding requires the Mac Docker provider")
            with local_site(args.task, args.local_site_port):
                asyncio.run(run(args, pipe))
        else:
            asyncio.run(run(args, pipe))
