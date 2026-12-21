# Helljumper

[English](README.md) · **简体中文**

**仍处于实验阶段，尚未完成桌面任务验收。** 当前优先验证 macOS 的真实可用性和延迟，OSWorld 成绩只作参考。新的状态接口已完成真实 TravelHub 视频缓存与持续规划会话的只读联调；目标定位尚未通过。见[当前实现](docs/video-state-macos-2026-12-18.md)与[第三步失败实测和修复](docs/travelhub-step3-2026-12-18.md)。

原生 `assist` 默认将指定窗口的连续视频交给 **EfficientStream‑0.8B**，从已提交的流式缓存中回答问题。**GPT‑6.1 Terra** 使用持续任务会话，只接收状态文字和操作回执，不接收截图。缓存追问不额外编码图片；真实键鼠输入的效果必须由后续视频确认。

权重固定版本并校验。24 GB Mac 可显式使用 `--bits 4 --compact`（语言线性层 INT4，共用的输入词表和输出投影 INT8），支持 `watch`、`bench replay` 和 `assist`。不指定精度时仍默认 BF16。见[真实运行数据、语义误报和复现命令](docs/efficientstream-runtime-2026-12-20.md)。状态模式没有模型或截图兜底。

[MiniCPM-o 4.5 官方全双工入口](docs/minicpm-duplex-2026-12-21.md)使用独立的 `helljumper duplex` 命令，支持视频、可选 WAV 输入和流式文字输出。可用 `--all-frames` 在离线回放中保留每一帧。

![合成报价单窗口从加载中变为可操作](fixtures/quote/web/quote-preview.gif)

*演示输入为合成报价单，页面会在观察过程中发生变化。[视频](fixtures/quote/web/quote.mp4) · [网页源码](fixtures/quote/web/index.html)*

## 本地回放

准备 Python 3.12 和 [uv](https://docs.astral.sh/uv/)。以下命令使用真实本地模型回放内置场景。须先下载并校验权重；缺失时明确失败。离线回放不需要录屏权限。

```bash
git clone https://github.com/YeohsCode/helljumper.git
cd helljumper
uv run python -m helljumper.models.fetch efficientstream-mlx
uv sync --locked --python 3.12 --extra macos --extra mlx
uv run --extra mlx helljumper bench replay --fixture quote --backend efficientstream-mlx --fps 4 --chunk-ms 500 --fast
```

## 观察 Mac 窗口

给启动 Helljumper 的终端授予屏幕录制权限。首次运行先下载本地观察模型，再列出窗口，把示例中的 `123` 换成目标窗口 ID。以下命令仅在本机处理画面。

```bash
uv run python -m helljumper.models.fetch efficientstream-mlx
uv run --extra macos helljumper doctor
uv run --extra macos helljumper windows
uv run --extra macos --extra mlx helljumper watch --window 123 --backend efficientstream-mlx --seconds 10
```

## 启动视频状态规划

选择已在副屏打开的 TravelHub 窗口。需要真实屏幕录制、辅助功能权限，以及能调用配置模型的 Codex CLI 登录。默认 `stream` 模式目前要求 Codex stdio。

**决策服务收到的数据**是任务文字、带时间和源帧的模型状态文字、近期输入回执，不包含窗口截图。状态文字仍可能包含可见页面内容。`--record-model-text` 会在本机保留真实输出。

```bash
uv run --extra macos --extra mlx helljumper assist --window 123 --background \
  --bits 4 --max-pixels 230400 --start-only \
  --instruction "找到目的地框，输入 Paris，确认输入，等待并选中 Paris 建议项。"
```

`--start-only` 接通真实视频并取得首个计划后，在发送输入前停止。不使用它时默认只提出操作，加 `--execute` 才允许真实输入。Ctrl+C 停止。后台输入限制在所选窗口及应用内，不查找 AX 控件。

| 模式 | 连续观察 | 决策输入 |
|---|---|---|
| `stream`（原生 assist 默认） | EfficientStream 滚动缓存 | 状态文字、持续会话、最多四个条件步骤 |
| `hybrid`（旧诊断） | 本地观察器 | 最新截图与观察文字，每步独立会话 |
| `planner`（诊断） | 关闭 | 最新截图 |
| `direct`（OSWorld 诊断） | 本地后端 | 本地模型直接提出动作 |

坐标、目标变化和可见后置条件共同约束执行。缓存不可用或模型坐标格式错误会停止批次。**首次只读联调成功，但定位查询被拒绝，实际任务尚未通过。** [结果与复现](docs/video-state-macos-2026-12-18.md)。

## OSWorld 2.1 · 第 052 题

任务要求在 TravelHub 选择酒店套房。[每组 6 次决策](benchmarks/osworld/052-minicpm-6.json)时，三组都执行到了搜索步骤。[每组 16 次决策](benchmarks/osworld/052-minicpm-16.json)时，移动的优惠弹窗阻挡了预订流程。

| 组合 | 6 次上限 · 得分 / 用时 | 16 次上限 · 得分 / 用时 |
|---|---:|---:|
| Terra | 0 / 75.42 秒 | 0 / 237.39 秒 |
| MiniCPM + Terra | 0 / 103.12 秒 | 0 / 215.22 秒 |
| EfficientStream + Terra | 0 / 84.54 秒 | 0 / 304.24 秒 |

MiniCPM 组的 16 次决策中，前 8 次收到了本地观察文字。弹窗移动期间，后 8 次均未收到。一次决策耗时 6.55 秒，关闭按钮已移动约 175 像素。下一步将分开测量目标移动和输入执行延迟。[逐帧分析](docs/minicpm-plan.md) · [历史对照](docs/decision.md)

[评测环境](benchmarks/osworld/README.md)通过 Docker 和 QEMU 在 macOS 上运行 Ubuntu 来宾系统。模型权重和受限评测数据需要单独获取。Qwen3.5‑0.8B 用作单帧对照。

[报价单与本地实验](docs/examples.zh-CN.md) · [架构](docs/design.md) · [决策与语音](docs/decision.md) · [实验记录](benchmarks/README.md) · [项目进度](docs/progress.md) · [MIT 许可证](LICENSE)
