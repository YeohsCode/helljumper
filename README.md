# Helljumper

**English** · [简体中文](README.zh-CN.md)

**Experimental; no completed desktop-task acceptance.** Current work targets real macOS usability and latency; OSWorld scores are comparison references. The new state-only path has passed a real read-only TravelHub video/cache and persistent-planner integration check. Target grounding has not passed. See the [current implementation](docs/video-state-macos-2026-12-18.md) and [failed live step-three result and fixes](docs/travelhub-step3-2026-12-18.md).

Helljumper is an experimental desktop agent for Apple Silicon Macs. Its native `assist` path continuously sends one selected window to **EfficientStream‑0.8B** and queries the committed visual cache. **GPT‑6.1 Terra** maintains a task conversation and receives state text and action receipts, without screenshots. Cache reads do not encode additional images. Real input effects must be confirmed by subsequent video.

The checkpoint is pinned and verified. On a 24 GB Mac, `--bits 4 --compact` enables INT4 language linear layers and an INT8 shared input embedding/output projection in `watch`, `bench replay` and `assist`. BF16 remains the default. See the [runtime results, semantic errors and reproduction commands](docs/efficientstream-runtime-2026-12-20.md). No model or screenshot fallback is used in state-only mode.

The read-only [MiniCPM-o 4.5 duplex command](docs/minicpm-duplex-2026-12-21.md) accepts video and optional WAV input and streams text. Use `--all-frames` to retain every frame during offline replay.

![Synthetic quote window changing from loading to ready](fixtures/quote/web/quote-preview.gif)

*The synthetic quote fixture. The page changes while the agent is watching. [Video](fixtures/quote/web/quote.mp4) · [HTML source](fixtures/quote/web/index.html)*

## Try a replay locally

Use Python 3.12 and [uv](https://docs.astral.sh/uv/). Replay uses the real local checkpoint. Download and verify its weights first; missing weights cause an explicit failure. Offline replay needs no screen permission.

```bash
git clone https://github.com/YeohsCode/helljumper.git
cd helljumper
uv run python -m helljumper.models.fetch efficientstream-mlx
uv sync --locked --python 3.12 --extra macos --extra mlx
uv run --extra mlx helljumper bench replay --fixture quote --backend efficientstream-mlx --fps 4 --chunk-ms 500 --fast
```

## Watch a Mac window

Grant Screen Recording permission to the terminal that launches Helljumper. Download the local observer once, list the windows, then replace `123` with a window ID. The following commands keep the captured pixels on this Mac.

```bash
uv run python -m helljumper.models.fetch efficientstream-mlx
uv run --extra macos helljumper doctor
uv run --extra macos helljumper windows
uv run --extra macos --extra mlx helljumper watch --window 123 --backend efficientstream-mlx --seconds 10
```

## Start native video-state planning

Select a TravelHub window on a non-primary display. Screen Recording and Accessibility permissions are required. Sign in with a Codex CLI that can access the configured model. The default `stream` mode currently requires Codex stdio.

**Planner data:** task instructions, timestamped model-generated state text, and recent input receipts. The planner receives no screen images in this mode. State text can contain visible screen text. `--record-model-text` retains real outputs locally.

```bash
uv run --extra macos --extra mlx helljumper assist --window 123 --background \
  --bits 4 --max-pixels 230400 --start-only \
  --instruction "Find the destination field, enter Paris, and select its suggestion."
```

`--start-only` starts live video and obtains the first real plan, then stops before posting input. Without it, the default is proposal-only; `--execute` enables guarded real input. Press Ctrl+C to stop. Background operation remains confined to the selected window/application; it does not look up AX controls.

| Mode | Continuous observer | Decision input |
|---|---|---|
| `stream` (native assist default) | EfficientStream rolling visual cache | State text; persistent task conversation; up to four conditional steps |
| `hybrid` (legacy diagnostic) | Local observer | Latest screenshot plus observations; separate decision threads |
| `planner` (diagnostic) | Off | Latest screenshot |
| `direct` (OSWorld diagnostic) | Local backend | Local model proposes actions directly |

Target location, changed-state rejection and visible postconditions gate execution. A malformed or unavailable cache answer stops the batch. The first read-only integration succeeded; **the coordinate query was rejected and actual task completion remains unverified**. [Results and reproduction](docs/video-state-macos-2026-12-18.md).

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
