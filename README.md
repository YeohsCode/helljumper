# Helljumper

**English** · [简体中文](README.zh-CN.md)

Helljumper is an experimental desktop agent for Apple Silicon Macs. It watches one window continuously, proposes an action, then checks the screen again before acting. You can run the observer locally or pair it with a visual decision model. The default pairing is **EfficientStream‑0.8B + GPT‑6.1 Terra**.

**Next observer** · [MiniCPM-o 4.5 MLX 4bit evaluation plan](docs/minicpm-plan.md). The pinned download is 6.99 GB. On OSWorld 052 the 0.8B observer produced no spontaneous reports in 136 updates. We will compare both observers against Terra alone before changing the default.

![Synthetic quote window changing from loading to ready](fixtures/quote/web/quote-preview.gif)

*The synthetic quote fixture. The page changes while the agent is watching. [Video](fixtures/quote/web/quote.mp4) · [HTML source](fixtures/quote/web/index.html)*

## Try a replay locally

Use Python 3.12 and [uv](https://docs.astral.sh/uv/). The mock replay reads the bundled fixture and prints JSON events. It needs no model weights, login or screen access.

```bash
git clone https://github.com/YeohsCode/helljumper.git
cd helljumper
uv sync --locked --python 3.12
uv run helljumper bench replay --fixture quote --backend mock --fps 10 --chunk-ms 200 --fast
```

## Watch a Mac window

Grant Screen Recording permission to the terminal that launches Helljumper. Download the local observer once, list the windows, then replace `123` with a window ID. The following commands keep the captured pixels on this Mac.

```bash
uv run python -m helljumper.models.fetch efficientstream-mlx
uv run --extra macos helljumper doctor
uv run --extra macos helljumper windows
uv run --extra macos --extra mlx helljumper watch --window 123 --backend efficientstream-mlx --fps 4 --chunk-ms 500 --seconds 10
```

## Ask for an action

**Data sent to the planner** includes the task, screenshots of the selected window, recent actions and, in hybrid mode, observer events. OSWorld sends the guest desktop. Choose a window you are comfortable sharing with the configured service.

Sign in with a Codex CLI that has access to the selected model. The assistant suggests actions by default. Add `--execute` to enable supported operations in the selected foreground window. These require macOS Accessibility permission. Press Ctrl+C to stop.

```bash
uv run --extra macos --extra mlx helljumper assist --window 123 --instruction "Open the quote from supplier C"
```

Edit [helljumper.toml](helljumper.toml) or override it with `--mode`, `--decision-model`, `--decision-provider` and `--max-calls`. The optional `openai` provider reads `OPENAI_API_KEY` from the environment. Keep credentials out of the config file.

| Mode | Continuous observer | Decision input |
|---|---|---|
| `hybrid` (default) | Local EfficientStream‑0.8B | Latest screenshot, recent observations and action results |
| `planner` | Off | Latest screenshot and action results |
| `direct` (OSWorld) | Local backend | Local model proposes actions directly |

In hybrid mode, the observer keeps processing frames during planning. The planner receives a screenshot per request. A changed target blocks the action. A completion claim triggers a separate review on a fresh frame. Optional speech input uses local whisper.cpp transcription and can interrupt planning.

The default Codex transport reuses a single local process and opens an isolated thread for each decision. If the observer has no recent text, the agent asks a short question using the live video cache. Logs distinguish these answers from spontaneous events.

## What works today

### OSWorld 2.1 task 052

[With screen-change wake-up](benchmarks/osworld/052-terra-wake.json), both agents saw a blank page on the first request. Each waited once and executed three clicks. Both scored **0** after using all six calls. The two runs produced the same action sequence. The local observer described the site in all six replies but did not report the selected value or menu state.

| Mode | Extra wait before wake-up | Median Terra call | Episode duration |
|---|---:|---:|---:|
| Terra alone | 2.03 s | 6.61 s | 71.15 s |
| EfficientStream + Terra | 6.57 s | 7.95 s | 85.30 s |

Local replay identified two stale hints. The current code invalidates observations as soon as capture detects a changed screen. It also asks the observer to read visible text and checks a wider neighborhood around single clicks when distant images load. These changes followed the scored run.

### Earlier fixed-interval comparison

[Matched runs](benchmarks/osworld/052-terra-paired.json) used the same model, guest image and six-call limit. Both exhausted that limit.

| Mode | Score | Median Terra call | Executed actions | Total tokens |
|---|---:|---:|---:|---:|
| Terra alone | 0 | 6.80 s | 1 click | 53,179 |
| EfficientStream + Terra | 0 | 5.82 s | 0 | 53,517 |

The observer encoded 170 frames. It stayed silent on all 85 updates. Each of the six planning requests included a prompted answer from the video cache. Terra chose WAIT every time. The measured latency covers the Terra call, excluding local observation. The new wait-for-change behavior was added after these runs. Set `wait_heartbeat_s = 0` to reproduce their polling behavior.

### Earlier run

[OSWorld 2.1 task 052](benchmarks/osworld/052-hybrid.json) scored **0** in the first hybrid run. The observer encoded 538 frames and returned silence on all 269 updates. Terra proposed five clicks. Two executed and three were blocked after the screen changed. The run stopped at its six-call budget. Decision latency ranged from 14.56 to 54.50 seconds.

The [benchmark setup](benchmarks/osworld/README.md) runs an Ubuntu guest via Docker and QEMU on macOS. Model weights and gated benchmark data are separate downloads. Qwen3.5‑0.8B is the single-frame comparison model.

[Architecture](docs/design.md) · [Planner and voice](docs/decision.md) · [Experiments](benchmarks/README.md) · [Progress](docs/progress.md) · [MIT license](LICENSE)
