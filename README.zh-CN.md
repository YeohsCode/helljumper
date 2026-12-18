# Helljumper

[English](README.md) · **简体中文**

Helljumper 是面向 Apple Silicon Mac 的实验性桌面助手。它持续观察指定窗口，提出下一步操作，并在执行前重新核对画面。可以只在本地观察，也可以启用视觉决策模型。默认组合为 **EfficientStream‑0.8B + GPT‑6.1 Terra**。

**下一轮观察模型** · [MiniCPM-o 4.5 MLX 4bit 评估计划](docs/minicpm-plan.md)。固定版本下载量为 6.99 GB。052 中 0.8B 的 136 次流式更新全部静默，下一轮将对照两个观察模型与 Terra 单独决策的表现，再决定默认配置。

![合成报价单窗口从加载中变为可操作](fixtures/quote/web/quote-preview.gif)

*演示输入为合成报价单，页面会在观察过程中发生变化。[视频](fixtures/quote/web/quote.mp4) · [网页源码](fixtures/quote/web/index.html)*

## 本地回放

准备 Python 3.12 和 [uv](https://docs.astral.sh/uv/)。以下命令用模拟后端回放内置场景，逐行输出 JSON 事件，无需模型权重、账号或录屏权限。

```bash
git clone https://github.com/YeohsCode/helljumper.git
cd helljumper
uv sync --locked --python 3.12
uv run helljumper bench replay --fixture quote --backend mock --fps 10 --chunk-ms 200 --fast
```

## 观察 Mac 窗口

给启动 Helljumper 的终端授予屏幕录制权限。首次运行先下载本地观察模型，再列出窗口，把示例中的 `123` 换成目标窗口 ID。以下命令仅在本机处理画面。

```bash
uv run python -m helljumper.models.fetch efficientstream-mlx
uv run --extra macos helljumper doctor
uv run --extra macos helljumper windows
uv run --extra macos --extra mlx helljumper watch --window 123 --backend efficientstream-mlx --fps 4 --chunk-ms 500 --seconds 10
```

## 让助手提出操作建议

**发送给决策服务的数据**包括任务文字、指定窗口截图和近期操作。混合模式还会发送观察事件。OSWorld 发送来宾桌面画面。请只选择可以分享给该服务的窗口。

使用有权限调用所选模型的 Codex CLI 登录。助手默认只给出建议。加上 `--execute` 后，可在指定的前台窗口执行受支持的操作，需要 macOS 辅助功能权限。按 Ctrl+C 停止。

```bash
uv run --extra macos --extra mlx helljumper assist --window 123 --instruction "打开供应商 C 的报价单"
```

修改 [helljumper.toml](helljumper.toml)，或用 `--mode`、`--decision-model`、`--decision-provider` 和 `--max-calls` 覆盖配置。可选的 `openai` 服务从环境变量读取 `OPENAI_API_KEY`。请勿把密钥写入配置文件。

| 模式 | 连续观察 | 决策输入 |
|---|---|---|
| `hybrid`（默认） | 本地 EfficientStream‑0.8B | 最新截图、近期观察和操作回执 |
| `planner` | 关闭 | 最新截图和操作回执 |
| `direct`（OSWorld） | 本地后端 | 本地模型直接提出动作 |

混合模式下，决策期间本地模型继续处理视频。决策模型每次请求接收一张截图。目标发生变化时，助手会拦截动作。模型提出完成任务后，助手会再用新画面独立复核。可选的语音输入通过本地 whisper.cpp 转写，支持说话打断。

默认复用一个 Codex 进程，每次决策单独创建临时会话。观察器近期没有文字输出时，助手从当前视频缓存追问一次。日志分别统计主动报告和追问回答。

## 实测进展

### OSWorld 2.1 第 052 题

[画面变化唤醒实测](benchmarks/osworld/052-terra-wake.json)中，两个助手首次看到的都是白屏，之后各主动等待 1 次、实际点击 3 次。两组提出的动作序列一致，均耗尽 6 次调用，得分 **0**。本地模型的 6 条回答都只描述了站点，没有报告选中值或菜单状态。

| 模式 | 额外等待至唤醒 | Terra 调用中位耗时 | 任务用时 |
|---|---:|---:|---:|
| Terra 单独决策 | 2.03 秒 | 6.61 秒 | 71.15 秒 |
| EfficientStream + Terra | 6.57 秒 | 7.95 秒 | 85.30 秒 |

本地回放定位到 2 条跨画面的旧观察。实跑后，采集端增加了画面变化时立即清除旧观察的处理，追问改为直接读界面文字。单击复核也增加了对目标周围区域的检查，允许远处图片加载。

### 早期固定间隔对照

[同预算对照](benchmarks/osworld/052-terra-paired.json)使用相同的决策模型、来宾镜像和 6 次调用上限。两组均耗尽调用预算。

| 模式 | 得分 | Terra 调用中位耗时 | 实际操作 | 总 token 数 |
|---|---:|---:|---:|---:|
| Terra 单独决策 | 0 | 6.80 秒 | 点击 1 次 | 53,179 |
| EfficientStream + Terra | 0 | 5.82 秒 | 0 次 | 53,517 |

本地模型编码了 170 帧，85 次更新全部静默。6 次规划请求都带上了视频缓存追问回答，Terra 全部选择等待。表中延迟只统计 Terra 调用，本地观察耗时另计。两轮运行后新增了等待画面变化的逻辑，设置 `wait_heartbeat_s = 0` 可以复现本轮的固定请求间隔。

### 首轮记录

[OSWorld 2.1 第 052 题](benchmarks/osworld/052-hybrid.json)首次混合运行得 **0 分**。本地模型编码了 538 帧，269 次更新全部静默。Terra 提出 5 次点击，实际执行 2 次，另外 3 次因画面变化被拦截。达到本轮 6 次调用上限后结束。单次决策耗时 14.56 至 54.50 秒。

[评测环境](benchmarks/osworld/README.md)通过 Docker 和 QEMU 在 macOS 上运行 Ubuntu 来宾系统。模型权重和受限评测数据需要单独获取。Qwen3.5‑0.8B 用作单帧对照。

[报价单与本地实验](docs/examples.zh-CN.md) · [架构](docs/design.md) · [决策与语音](docs/decision.md) · [实验记录](benchmarks/README.md) · [项目进度](docs/progress.md) · [MIT 许可证](LICENSE)
