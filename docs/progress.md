# Helljumper 进度 · 2026-12-18

> 最新：优先 EfficientStream，新增 pair-compare v3、历史观察分类、运行溯源和延迟边界记录。052 原站点截图已执行 INT4 缓存诊断，官方 Ubuntu 任务仍未重跑；详情面板仍有供应商误读。见 [EfficientStream 修复与实际结果](efficientstream-repair-2026-12-18.md)。下方为早先记录。

> 本文下方为远端 b4d5efb 的历史进度。迁移后新增缓存策略 `text_anchor_model_compare_commit_v2`，尚未通过真实模型复验。当前本机 EfficientStream 加载被实际内存压力检查拦截，MiniCPM checkpoint 缺失。工程检查不代表模型、动作或 OSWorld 验收。详见 [审计记录](audit-2026-12-18.md)。

## 当前状态

默认组合为 MiniCPM-o 4.5 MLX 4bit + GPT‑6.1 Terra。Mac 助手、OSWorld 混合模式和报价单演示已切换。EfficientStream‑0.8B 保留为历史对照。5 秒报价单回放中，MiniCPM 编码了全部 5 个采样帧，读出“加载中”变为“已加载”。

## OSWorld 2.1 第 052 题

| 组合 | 6 次上限 · 得分 / 用时 | 16 次上限 · 得分 / 用时 |
|---|---:|---:|
| Terra | 0 / 75.42 秒 | 0 / 237.39 秒 |
| MiniCPM + Terra | 0 / 103.12 秒 | 0 / 215.22 秒 |
| EfficientStream + Terra | 0 / 84.54 秒 | 0 / 304.24 秒 |

[6 次对照](../benchmarks/osworld/052-minicpm-6.json)中，MiniCPM 发出 4 条变化报告，送达 0 条。等待当前页面的报告和追问现在共用 2.5 秒，追问期间切页会丢弃旧回答并等候新报告。[16 次对照](../benchmarks/osworld/052-minicpm-16.json)中，Terra 收到了 2 条首帧或变化报告和 6 条追问回答。MiniCPM 组的 10 次动作因画面改变被拦截。详见[请求帧与回复帧对比](minicpm-plan.md)。

来宾显示器休眠导致一次无效运行，保留本地日志并重新启动来宾完成评分。评测入口已增加来宾防休眠和任务启动前的画面检查。GNOME 服务启动较慢时在现有超时内重试。

## 下一步

1. 记录从截图、模型回复、动作发出到界面反馈的时间，分离决策延迟和来宾执行延迟。
2. 用已保存的帧对评估移动目标跟踪，量化位置误差和误匹配。目标不可确认时继续拦截。
3. 让持续动画期间仍然有效的观察可被决策层使用，保留切页后旧内容立即失效的规则。

## 切换前的 EfficientStream 与 Terra 对照

[052 画面变化唤醒对照](../benchmarks/osworld/052-terra-wake.json)已完成。两个模式各等 1 次、执行 3 次点击、得 0 分。两组都在 6 次调用后结束。6 对画面的本地回放查出 2 条旧观察，采集端已增加即时失效检查。

[052 同预算对照](../benchmarks/osworld/052-terra-paired.json)已完成。两组各调用 GPT‑6.1 Terra 6 次，得分均为 0。单独决策组执行 1 次点击，混合组 6 次均等待。混合组每次都拿到了视频缓存追问文字，主动报告仍为 0。两组的决策中位耗时分别为 6.799 和 5.817 秒。

当时的[混合模式](decision.md)由 EfficientStream‑0.8B 观察，GPT‑6.1 Terra 决策。[OSWorld 052 实跑](../benchmarks/osworld/052-hybrid.json)中，Terra 给出 1 次等待和 5 次点击。3 次点击在复核时画面已经变化，主机执行 2 次。170.84 秒后达到本轮 6 次调用上限，官方得分 0。0.8B 编码 538 帧，269 次更新全部静默。每次决策都有原图，均无观察文本。实跑后增加了静默时仍可用的观察时间和刷新记录。

## 本地模型结果

**本地 0.8B 能持续接收画面，主动操作没有达到验收目标。** 在报价单窗口中，60 个需要点击的任务均未发出点击。事件 F1 目标为 0.90，简单任务成功率目标为 90%。

| 实验 | 实测结果 |
|---|---|
| [网页流式缓存对照](../benchmarks/quote-cache-paired.jsonl) | 同一段 50 帧画面，保留旧画面时末尾误答加载中，刷新后答已加载。两组都在第 7 片主动报告变化。[实时网页](../benchmarks/quote-cache-live.jsonl)追问答出已加载、蓝色、可用 |
| [ScreenCaptureKit 连续推理](../benchmarks/vision/README.md) | 同一代码运行 150 条。打开 0/30，改口 0/30，重试 2/30，取消和保持加载各 30/30 |
| [Qwen3.5-0.8B 单帧](../benchmarks/streaming/summary.json) | 权重已校验。相同画面下 245 次均回答 READY，10 次事件全部漏检，误报 8 次，F1 为 0 |
| [8 个场景的状态识别](../benchmarks/streaming/README.md) | BF16、INT8、INT4 的 F1 分别为 0.267、0.267、0.333，各漏掉 8/10 次事件 |
| [动态画面 5 Hz](../benchmarks/cadence/README.md) | [刷新改动前的三轮长测](../benchmarks/cadence/full-v1/README.md)共编码 18000 帧，复用与丢片均为 0，更新 P95 分别为 191.2、193.3 和 195.8 ms |
| [中文文字和控件](../benchmarks/streaming/README.md#中文文字与控件) | 三档分辨率、三档字号、三种图像处理、两种控件共 54 组。点命中和完整状态变化识别均为 0/54 |
| [OSWorld 2.1](../benchmarks/osworld/README.md) | 6 份代码通过校验。流式组已跑 052、068、101，均得 0 分。[052 对照](../benchmarks/osworld/052-paired.json)单帧组点击 30 次后超时 |

[Skydive 与 Freefall 架构对照](skydive-freefall.md) · [101 逐片证据](../benchmarks/osworld/101-trace.json)

## 工程改动

- [视频后端](../src/helljumper/models/efficientstream_mlx.py)在当前轮写入回复尾部和结束标记，再计算整轮 KV 长度。默认逐帧编码，单列复用帧、排队与丢片。[两次 46 片回放](../benchmarks/cadence/repaired/kv.jsonl)各触发 4 次淘汰。
- [报价单批测](../fixtures/quote/batch.py)连续采集窗口并调用流式后端。模型输出报价编号和按钮位置。应用按预测点派发点击，评分脚本离线核对目标和时序。代码版本、协议或权重混用会中止评分。
- [OSWorld 主机](../benchmarks/osworld/host.py)接入 QEMU 直接读屏、WebSocket 和截图轮询，支持键盘、快捷键、右键、双击和拖拽。滚动和提交不比较整张截图，动作被拒绝时记录原因。[比较器](../benchmarks/osworld/compare.py)允许跨入口配对。
- [P2 单窗口命令](desktop.md)支持 AX、OCR、聚焦、翻页、快捷键和选区输入。[测试](../tests)覆盖流式淘汰、视觉定位、macOS 像素解包、AppKit 点击、OSWorld 主机与评分。

## 进展与后续安排

1. [单帧与视频窗口对照](../benchmarks/vision/paired.json)已完成 150 对，双方都没有发出点击。流式模型 33 次提前报告详情，27 次只等待或静默。单帧模型 60 次都在等待。两组均未提出打开动作。
2. [原计划第六节](INIT.md#6-性能实验和决策)的 [24 轮长测](../benchmarks/cadence/full-v1/README.md)已完成。5 Hz 的三轮均达标，100 ms 更新预算未达标。
3. 将语义漏报、动作格式和坐标错误分开处理。在相同任务上对照纯视觉与系统 OCR、AX 辅助模式。
4. [Mac 上的 OSWorld 环境](../benchmarks/osworld/README.md)已下载并校验 14.89 GB 的官方系统盘归档。[实测记录](../benchmarks/osworld/mac-docker-display.json)显示，Ubuntu 桌面已启动，QEMU 直接读屏实收 3.89 FPS。EfficientStream 编码了全部 20 帧，10 次更新中 9 次沿用上下文。官方控制器发出快捷键后，回传画面出现终端窗口。题库和素材库已获授权。首轮 052 使用官方 TravelHub，主机采集 271 帧，模型编码 228 帧，产生 114 次回复，113 次格式无效，最后一次提交 DONE。
5. 8 GB 和 16 GB 办公负载测试需要对应实机，当前设备为 64 GiB M4 Pro。
