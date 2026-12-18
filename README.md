# Helljumper

**English** · [简体中文](README.zh-CN.md)

**Not accepted.** Published OSWorld runs have no successful task. The integrated cache changes still require real-model revalidation. Engineering checks do not establish model capability. See the [audit and migration record](docs/audit-2026-12-18.md).

Helljumper is an experimental desktop agent for Apple Silicon Macs. It watches one window continuously, proposes an action, then checks the screen again before acting. You can run the observer locally or pair it with a visual decision model. The default pairing is **MiniCPM-o 4.5 MLX 4bit + GPT‑6.1 Terra**.

The [local observer](docs/minicpm-plan.md) downloads 6.99 GB, samples one frame per second and keeps eight seconds of visual context. In the quote replay it reported the change from loading to ready.

![Synthetic quote window changing from loading to ready](fixtures/quote/web/quote-preview.gif)

*The synthetic quote fixture. The page changes while the agent is watching. [Video](fixtures/quote/web/quote.mp4) · [HTML source](fixtures/quote/web/index.html)*

## Try a replay locally

Use Python 3.12 and [uv](https://docs.astral.sh/uv/). Replay uses the real local checkpoint. Download and verify its weights first; missing weights cause an explicit failure. Offline replay needs no screen permission.

```bash
git clone https://github.com/YeohsCode/helljumper.git
cd helljumper
uv run python -m helljumper.models.fetch minicpm-o-4_5-mlx-4bit
uv sync --locked --python 3.12 --extra macos --extra mlx
uv run --extra mlx helljumper bench replay --fixture quote --backend minicpm-o-4_5-mlx-4bit --fps 1 --chunk-ms 1000 --fast
```

## Watch a Mac window

Grant Screen Recording permission to the terminal that launches Helljumper. Download the local observer once, list the windows, then replace `123` with a window ID. The following commands keep the captured pixels on this Mac.

```bash
uv run python -m helljumper.models.fetch minicpm-o-4_5-mlx-4bit
uv run --extra macos helljumper doctor
uv run --extra macos helljumper windows
uv run --extra macos --extra mlx helljumper watch --window 123 --backend minicpm-o-4_5-mlx-4bit --seconds 10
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
| `hybrid` (default) | Local MiniCPM-o 4.5 MLX 4bit | Latest screenshot, recent observations and action results |
| `planner` | Off | Latest screenshot and action results |
| `direct` (OSWorld) | Local backend | Local model proposes actions directly |

In hybrid mode, the observer keeps processing frames during planning. The planner receives a screenshot per request. A changed target blocks the action. A completion claim triggers a separate review on a fresh frame. Optional speech input uses local whisper.cpp transcription and can interrupt planning.

The default Codex transport reuses a single local process and opens an isolated thread for each decision. If the observer has no recent text, the agent asks a short question using the live video cache. Logs distinguish these answers from spontaneous events.

## OSWorld 2.1 · Task 052

The task asks the agent to select a hotel suite on TravelHub. In the [six-call runs](benchmarks/osworld/052-minicpm-6.json), all three agents reached the search step. In the [sixteen-call runs](benchmarks/osworld/052-minicpm-16.json), a moving offer dialog blocked the booking flow.

| Configuration | 6 calls · score / time | 16 calls · score / time |
|---|---:|---:|
| Terra | 0 / 75.42 s | 0 / 237.39 s |
| MiniCPM + Terra | 0 / 103.12 s | 0 / 215.22 s |
| EfficientStream + Terra | 0 / 84.54 s | 0 / 304.24 s |

With MiniCPM, Terra received local text on 8 of 16 calls. None reached the last eight calls while the dialog was moving. Its Close button moved about 175 pixels during one 6.55-second decision. The next step is to measure target motion and input delivery delay separately. [Frame analysis](docs/minicpm-plan.md) · [Earlier runs](docs/decision.md)

The [benchmark setup](benchmarks/osworld/README.md) runs an Ubuntu guest via Docker and QEMU on macOS. Model weights and gated benchmark data are separate downloads. Qwen3.5‑0.8B is the single-frame comparison model.

[Architecture](docs/design.md) · [Planner and voice](docs/decision.md) · [Experiments](benchmarks/README.md) · [Progress](docs/progress.md) · [MIT license](LICENSE)
