# 报价单回归记录

## ScreenCaptureKit 连续推理

[批量脚本](../../fixtures/quote/batch.py)按种子启动 AppKit 窗口，ScreenCaptureKit 以 10 FPS 采集。每 200 ms 封片，模型连续调用 `update()`。改口或停止时取消旧任务。窗口等待实际加载时长后切换状态，保持加载组持续 5 秒。

[解析器](../../src/helljumper/harness/vision.py)从模型输出中读取供应商、报价编号和坐标。应用在预测点命中可用的“打开”按钮后派发点击。模型再读详情编号，评分脚本按应用事件核对目标和时间。每条记录携带代码摘要、协议、模型修订号和精度，混合条件会中止评分。

### 2026-12-17 · EfficientStream-0.8B BF16

[全部 150 条](stream-v1/records.jsonl) · [逐项评分](stream-v1/summary.json) · [88 条失败](stream-v1/failures.jsonl)

| 场景 | 通过 | 观察结果 |
|---|---:|---|
| 打开 B 并核对详情 | 0/30 | 0 次点击 |
| 改成 C 并核对详情 | 0/30 | 0 次点击 |
| 提示重试 | 2/30 | 28 次漏报 |
| 用户停止 | 30/30 | 取消后 0 次点击 |
| 保持加载 | 30/30 | 0 次点击 |

共 2712 次推理，编码 5424 帧，队列丢弃 3 片。1861 次输出静默。60 个打开或改口任务均未发出点击，首次正确点击耗时没有样本。停止和保持加载检验的是动作抑制。

### Qwen3.5-0.8B 同条件对照

[Qwen 的 150 条窗口记录](qwen-v1/records.jsonl) · [单帧评分](qwen-v1/summary.json) · [逐场景配对](paired.json)

两组使用相同的代码摘要、种子、布局和时间预算。单帧组每片独立读取最后一帧，打开 B 和改成 C 各 0/30，停止和保持加载各 30/30。重试提示出现后，13/30 条至少一次输出原文“加载失败，请重试”，0/30 条触发通知。两组均没有成功点击，配对点击延迟为空。

### 点击任务失败位置

[对照脚本](../compare_vision.py)按应用记录的列表就绪时刻筛选此后提交的片段，每个任务只归入一类。模型提前输出 `DETAIL` 时，应用仍在列表页。两组都没有输出过 `OPEN`，点击执行器没有收到坐标。

| 模型和指令 | 只等待或静默 | 提前报告详情 | 提出打开动作 |
|---|---:|---:|---:|
| EfficientStream 打开 B | 26 | 4 | 0 |
| EfficientStream 改成 C | 1 | 29 | 0 |
| Qwen 打开 B | 30 | 0 | 0 |
| Qwen 改成 C | 30 | 0 | 0 |

## 历史单帧问答

旧脚本用手动时钟直接渲染 AppKit 窗口，调用 `final_question()` 逐张读图，跳过 ScreenCaptureKit 和流式 `update()`。旧定位规则使用右侧按钮列、尺寸范围、对比度阈值 90 和编号前缀 `RFQ-248`。应用通过 `hitTest` 和 `performClick` 派发动作。

[报价单模板](../../src/helljumper/streaming/sources.py)随机改变行序、按钮位置和加载时长。四个正常分支共用 30 个种子，重试另用 30 个。

| 场景 | 首轮通过 | 修复后重跑 |
|---|---:|---:|
| 打开 B 并验证编号 | 30/30 | — |
| 改成 C 并验证编号 | 30/30 | — |
| 停止 | 30/30 | — |
| 保持加载 | 30/30 | — |
| 提示重试 | 0/30 | 30/30 |

[首轮重试记录](before-retry.jsonl)里，解析器将繁体“加載失敗，請重試”判为等待。补充繁体关键词后只重跑了重试分支。[合并记录](records.jsonl)和[评分](summary.json)包含首轮 120 条及重跑 30 条。

## 历史实时窗口

从应用发出加载完成的呈现调用开始计时，单位为毫秒。

| 运行 | 收到模型报告 | 下发点击 | 验证详情 |
|---|---:|---:|---:|
| [打开 B](live/open.jsonl) · [真值](live/open-truth.jsonl) | 650 | 1550 | 1901 |
| [启用视觉特征复用](live/launch.jsonl) · [真值](live/launch-truth.jsonl) | 650 | 1501 | 1852 |

[目标框](guide.png)和[标注事件](live/guide.jsonl)来自流式报告。[早期打开 B](live/open-before.jsonl)、[改口](live/retarget.jsonl)和[重试](live/retry.jsonl)使用画面稳定后的单帧复读。[停止记录](live/stop.jsonl)保留取消过程。

## 复现

```bash
uv run python benchmarks/score_vision.py benchmarks/vision/records.jsonl runs/rescore
uv run --extra macos --extra mlx python fixtures/quote/batch.py runs/vision
uv run python benchmarks/score_vision.py runs/vision runs/scored
uv run --extra macos --extra mlx python fixtures/quote/replay.py open --vision
```

第一行只读已保留记录。批量运行按场景与种子逐项保存，中断后在同目录跳过已完成项。代码或权重改变时使用新目录。实时入口还可传入 guide、retarget、retry 和 stop。Guide 仅保存合成应用的截图。
