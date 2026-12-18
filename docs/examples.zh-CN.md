# 本地实验与报价单演示

[项目首页](../README.zh-CN.md) · 在项目根目录执行下列命令。

## 报价单演示

准备好环境和权重后，可在 Finder 双击 [报价单演示.command](../报价单演示.command)。它使用本地解释器和已有权重，默认执行“等报价单加载完成，打开供应商 B 的报价。如果出现重试提示，先告诉我”。用 `--instruction` 指定打开供应商 B 或 C 的报价。

本地 MiniCPM-o 4.5 MLX 4bit 权重已就绪时，在仓库根目录运行。第一条只画框，第二条在测试应用内执行，第三条回放加载期间改成 C。交互时可按 ⌘K 改成 C，⌘. 停止。

```bash
uv run --extra macos --extra mlx python fixtures/quote/demo.py --vision --guide
uv run --extra macos --extra mlx python fixtures/quote/demo.py --vision --target B
uv run --extra macos --extra mlx python fixtures/quote/replay.py retarget --vision
```

模型连续读取 AppKit 窗口画面，输出供应商、报价编号和按钮坐标。程序复核画面和目标按钮后在应用内点击，再将详情页编号与模型先前读出的编号比对。

[本轮窗口实测](../benchmarks/vision/README.md)中，打开 B 和改成 C 共 60 条，模型发出 0 次点击。重试提示命中 2/30。[旧版定位截图](../benchmarks/vision/guide.png) · [旧版实时动作](../benchmarks/vision/live/open.jsonl)

## 从空环境开始

先按首页下载并校验真实模型；以下命令缺少权重时明确失败。

```bash
uv sync --python 3.12 --locked
uv run pytest -q
uv run --extra mlx helljumper bench replay --fixture quote --fps 1 --chunk-ms 1000 --backend minicpm-o-4_5-mlx-4bit
uv run --extra macos helljumper doctor
uv run --extra macos helljumper watch --backend minicpm-o-4_5-mlx-4bit --fps 1 --chunk-ms 1000 --seconds 5
```

省略 `--seconds` 会持续运行，按 Ctrl+C 取消。Watch 默认采集主屏，可用 `--window ID` 限定窗口。没有屏幕录制权限时，运行 `uv run helljumper watch --backend minicpm-o-4_5-mlx-4bit --fixture quote` 或 `uv run helljumper watch --backend minicpm-o-4_5-mlx-4bit --video path/to/file.mp4`。`doctor` 显示当前权限。

每行标准输出是一个 JSON 对象。Watch 隐藏 Silence 和 Standby，bench 保留每次更新和过载缺口。最后一行是汇总。事件只来自真实模型输出。默认按 PTS 定时回放，`--fast` 逐片等待推理完成，用于离线复现。

## 可复现输入

```bash
uv run python fixtures/quote/render.py runs/quote.mp4 --seed 0
uv run helljumper bench replay --video runs/quote.mp4 --fast > runs/quote.events.jsonl
```

第一条命令在视频旁写独立的真值文件，第二条运行真实模型回放。种子 0 进入正常流程，种子 1 出现重试提示。macOS 使用系统中文字体，缺少该字体时使用英文画面。生成输入和工程检查不能证明模型成功。

## AppKit 控件辅助演示

```bash
uv run --extra macos python fixtures/quote/app.py --seed 0
uv run --extra macos python fixtures/quote/demo.py --seed 0 --guide
uv run --extra macos python fixtures/quote/demo.py --seed 0 --exit-on-success
uv run --extra macos python fixtures/quote/demo.py --seed 1
```

逐条运行。第一条启动独立测试窗口，标准输出给出窗口 ID、呈现调用时间与行位真值。可另开终端用 Watch 观察该 ID。其余命令都是辅助组，通过本应用的 AppKit 控件查找目标并标注或触发按钮，下一次观察再核验详情编号。加载时可点“改成 C”或“停止”，快捷键为 ⌘K 和 ⌘.。检测到重试会暂停。真值走 stdout，辅助事件走 stderr。

### 用本地 MiniCPM-o 触发测试应用动作

已有本地 MiniCPM-o 权重时运行下列命令。第一条启动交互演示，可在加载期间按 ⌘K 或 ⌘.。第二条回放改口，参数可换成 `open`、`stop`、`retry`。第三条复算历史记录。

```bash
uv run --extra macos --extra mlx python fixtures/quote/demo.py --model --seed 0
uv run --extra macos --extra mlx python fixtures/quote/replay.py retarget
uv run python benchmarks/score_actions.py
```

模型报告加载完成后，AppKit 查找对应的按钮并核验详情编号。stdout 输出评分数据，stderr 记录模型输出和应用事件。

## 默认模型回放

```bash
uv run python -m helljumper.models.fetch minicpm-o-4_5-mlx-4bit
uv run --extra mlx helljumper bench replay --video fixtures/quote/web/quote.mp4 --backend minicpm-o-4_5-mlx-4bit
```

## 旧版 0.8B 模型对照

在 Apple Silicon 上运行。显式安装命令需要访问 Hugging Face，两套模型约 3.5 GB。默认路径为工作目录的 `.local/models/`，可用 `HELLJUMPER_MODELS` 指向独立目录。下载时按文件或 64 MiB 分块续传，最后验证哈希。

```bash
uv run python -m helljumper.models.fetch efficientstream-mlx qwen-frame
uv run --extra mlx helljumper bench replay --fixture quote --fps 10 --chunk-ms 200 --backend efficientstream-mlx
uv run --extra mlx python research/check_mlx.py --steps 64
uv run --extra macos --extra mlx helljumper watch --backend efficientstream-mlx --fps 10 --chunk-ms 200 --seconds 5
uv run --extra mlx helljumper bench compare --baseline qwen-frame --candidate efficientstream-mlx --fixture quote
```

比较命令依次运行两个后端。实时过载时实际消费的片段可能不同，可加 `--fast` 对齐每次输入。进程峰值属于本次命令整个进程，独立测量内存时请分别运行。日志记录状态标签、时间、编码和复用帧数。原文保存在进程内的 `VisualEvent.raw`。用 `--max-pixels` 调整输入分辨率，`--reuse-visual` 启用相邻片段的视觉特征复用。

[架构、模型与隐私](design.md) · [原始计划](INIT.md) · [上游快照](../research/upstream.json)
