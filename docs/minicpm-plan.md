# MiniCPM-o 4.5 MLX 4bit 评估计划

2026-12-18 · Apple Silicon Mac · [配对记录](../benchmarks/osworld/052-terra-wake.json) · [模型文件清单](../src/helljumper/models/manifest.json)

## 为什么换观察模型

在 OSWorld 2.1 第 052 题中，Terra 单独决策和加入 EfficientStream‑0.8B 后的动作序列相同。两组都执行了 3 次点击，耗尽 6 次调用后得 0 分。混合组耗时多了 14.15 秒。单题结果还无法分离来宾速度和本地推理的影响。

| 指标 | Terra | EfficientStream‑0.8B + Terra |
|---|---:|---:|
| 任务耗时 | 71.15 秒 | 85.30 秒 |
| 单次决策中位耗时 | 6.61 秒 | 7.95 秒 |
| 总 token | 53,284 | 53,672 |

0.8B 编码了 272 帧，136 次更新全部静默。6 次主动追问只得到站点描述，其中 2 次的源帧已经过时。后续回放中，直接读文字能读对 9 个有正文画面中的 8 个标题，但仍会把已填写的值读成占位文字。采集端已增加过期观察检查。下一轮重点检查控件何时可用、菜单是否展开、用户选择是否生效。

## 选型与成本

当前默认观察器为 [andrevp 的 MiniCPM-o 4.5 MLX 4bit](https://huggingface.co/andrevp/MiniCPM-o-4_5-MLX-4bit)。继续由 GPT‑6.1 Terra 决策。保留原有 0.8B 路径和单独使用 Terra 的对照。Qwen3.5‑0.8B 继续用于单帧基线。

- [固定版本](https://huggingface.co/andrevp/MiniCPM-o-4_5-MLX-4bit/tree/2f69d71c5aa81cc5ccc2fd1918b921e611c058db)共 23 个文件、6,987,182,018 字节。两片权重合计 6,972,276,168 字节。下载时须另留合并最大分片的临时空间。
- [社区模型卡](https://huggingface.co/andrevp/MiniCPM-o-4_5-MLX-4bit#streaming-mode-full-duplex)给出的屏幕采集为每秒 1 帧、448×448，音视频处理约 2.2 秒一片，峰值约 9 GB。采样频率和实际处理速度需要分开测量。小字可读性和积压是首要风险。
- MiniCPM 默认每秒采一帧，画面按 14 像素的补丁网格缩放，默认上限为 230,400 像素。OSWorld 将 1920×1080 原图单独交给 Terra。

## 执行顺序

1. **已完成下载与复制。** 系统盘独立副本的 23 个文件均已按固定版本校验。
2. **已接入视频观察。** 使用 mlx-vlm 的视觉和语言模块，Helljumper 维护跨帧 KV 缓存并在画面变化时触发报告。未启用 MiniCPM 音频与语音合成。
3. **先判断观察是否有用。** 使用同一段连续界面变化，标注首次可见时间。分别统计主动报告和追问结果、漏报、误报、过期率、更新 P95、丢帧、实际编码帧率和峰值内存。已有六对局部画面只用于定位错误。
4. **做同预算任务对照。** 在相同初始系统、权限、目标帧率、截图尺寸、提示词和等待策略下，比较 Terra、0.8B + Terra、MiniCPM + Terra。先以每组 6 次调用检查动作差异。如果再次耗尽调用，统一提高三组上限后再比较完成率。记录官方分数、实际操作、耗时和 token 开销。
5. **比较默认配置的收益。** 分别记录完成率、耗时和调用成本。

## 5 秒报价单视频回放

[视频](../fixtures/quote/web/quote.mp4)共 150 帧。两次都按原速送帧，模型输入为 630×350。每秒采 4 帧时，20 帧中编码 12 帧，队列丢弃 4 个双帧片段。改用每秒采 1 帧并立即提交，同时将提示词调整为只报告当前状态。后一次编码了全部 5 个采样帧，复用 0 帧，队列丢弃 0 帧。单次更新中位数 471 ms，最长 1,312 ms。

| 画面时间 | 观察结果 | KV token 数 |
|---|---|---:|
| 0 秒 | 加载中 | 119 |
| 1 秒 | 静默 | 193 |
| 2 秒 | 已加载 | 267 |
| 3 秒 | 静默 | 341 |
| 4 秒 | 静默 | 415 |

## 复现下载和回放

```bash
uv run --locked python -m helljumper.models.fetch minicpm-o-4_5-mlx-4bit
uv run --locked --extra mlx helljumper bench replay --video fixtures/quote/web/quote.mp4 --backend minicpm-o-4_5-mlx-4bit
```

默认目录为 `.local/models/minicpm-o-4_5-mlx-4bit`。可将 `HELLJUMPER_MODELS` 指向容量充足的模型父目录。重新运行同一命令会检查已完成文件并续传缺失字节。
