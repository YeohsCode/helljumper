# Helljumper

[English](README.md) · **简体中文**

**未验收。** OSWorld 已发布运行均未成功；EfficientStream INT4 缓存诊断已执行；官方 OSWorld 重跑仍缺来宾磁盘与运行环境。工程测试不代表模型能力。见[审计与迁移记录](docs/audit-2026-12-18.md)。

Helljumper 是面向 Apple Silicon Mac 的实验性桌面助手。它持续观察指定窗口，提出下一步操作，并在执行前重新核对画面。可以只在本地观察，也可以启用视觉决策模型。默认组合为 **EfficientStream‑0.8B + GPT‑6.1 Terra**。

[本地观察模型](docs/efficientstream-repair-2026-12-18.md)当前优先使用固定版本的原始 BF16 EfficientStream checkpoint，MiniCPM 保留为可选项。本次真实验证结果和 OSWorld 环境缺口见 [EfficientStream 修复记录](docs/efficientstream-repair-2026-12-18.md)。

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
