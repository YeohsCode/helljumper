# 实验记录

## 12 月 21 日 · 即时回执与滚动稳定性

[同题实测与等待排查](../docs/receipts-2026-12-21.md)已完成。四题第二次点击复查后等待中位数从 4,319 降到 56 毫秒。三个正例通过，空列表拒绝。仍有一次误点。研究驱动已更新，原生 assist 未改。

## 12 月 21 日 · 规划器启动时机与验收滚动

[19 次 Chrome 实测与失败记录](../docs/verification-2026-12-21.md)已归档。固定验收器提前启动后，规划器提前启动三题合计快 4.4%，两胜一负。原文章失败题已通过滚动后复核。联合判断通过三个正例，拒绝一个空列表，出现一次误点。

## 12 月 21 日 · 六个新页面换题复测

[交叉对照与失败记录](../docs/prestart-holdout-2026-12-21.md)已完成。两组各通过 5/6，共同成功五题合计耗时缩短 22.4%。独立验收持续更快，首次规划未见整体提速。文章筛选后两组都因画面滚到页脚而无法确认。

## 12 月 21 日 · 并行启动 Terra 空会话

[四题交叉实测与验收负例](../docs/prestart-2026-12-21.md)已完成。两组各正确完成 4/4，合计 123.36 秒降至 80.86 秒。机酒题一次启动前超时，已单列补跑。保留独立验收，不为预启动额外等待。

## 12 月 21 日 · 规划会话复用独立对照

[四题实测与时序修复](../docs/reuse-2026-12-21.md)已完成。两组均正确完成 4/4，复用组第二次规划中位数从 7.57 秒降到 3.89 秒，整题中位数从 30.70 秒降到 29.09 秒。继续保留独立验收。

## 12 月 21 日 · 新页面实测

[Chrome 三题交叉测试与 Terra 输入拆分](../docs/speed-2026-12-21.md)已完成。两组均正确完成 3/3，A 合计 102.70 秒，B 合计 93.94 秒。复用组两题第二次规划均较快，独立验收耗时波动明显。保留原生默认设置，后续优先单独验证跨画面会话复用和驱动耗时。

## 12 月 21 日 · MiniCPM-o 全双工与 Terra

[系统 Chrome 对照与独立复跑](../docs/duplex-batch-2026-12-21.md)已完成。两步组完成 4/4，Terra 调用 14 次，与 0.8B 加强核验组相同。单步组完成 2/4，两次中止原配置复跑均通过。主测 15 次动作后均未得到可用的本地确认，保留原生默认路径。

> 2026-12-18 审计：下列 mock、像素差分及应用内辅助动作记录仅为历史材料，均不构成真实模型或桌面任务验收。可执行 mock 与其评分入口已移除。当前能力边界和迁移后验证见 [审计记录](../docs/audit-2026-12-18.md)。历史模型输出保留原样，不能自动归因于迁移后的源码。

[项目进度](../docs/progress.md) · [OSWorld 2.1](osworld/README.md) · [更新耗时](cadence/README.md) · [报价单回归](vision/README.md)

## 评测选择

桌面任务采用 [OSWorld 2.1 流式交互分组](osworld/README.md)，观察任务完成率、总耗时和界面变化到首次正确动作的延迟。

已撤下 ScreenSpot-Pro。它给出一张截图和一句指令，评分看预测点是否落在框内。原测试每题重置缓存，EfficientStream-0.8B 无法使用此前画面，测试也没有加载、等待、短暂提示或动作后的反馈。静态点命中率回答不了连续观察是否减少漏检或缩短反应时间。

## 2026-12-21

[连续动作计划与实测](../docs/batch-live-2026-12-21.md) · [两轮对照、取消和反向检查](integration/batch-live-2026-12-21/)。

[持续视频流与固定延时复看](../docs/continuous-live-2026-12-21.md) · [主测、回归、静止干扰和压力记录](integration/continuous-live-2026-12-21/)。

[MiniCPM-o 4.5 官方全双工接入](../docs/minicpm-duplex-2026-12-21.md) · [逐单元记录](integration/minicpm-duplex-2026-12-21.json)。区分选择输入帧、模型听说决策、完成的回答和异常输出。

[MiniCPM 分阶段实测](../docs/minicpm-stages-2026-12-21.md)附菜单关闭前后原图。[六轮回放与四轮离线问答](integration/minicpm-stages-2026-12-21.json)分别记录采样、排队、生成、实际输出和过期情况。

[MiniCPM-o 4.5 MLX 4-bit 同题复测](../docs/travelhub-minicpm-2026-12-21.md)复用相同画面和评分规则。[逐次回答与负载结果](integration/travelhub-minicpm-2026-12-21.json)分别记录刷新前的比较、提交后的缓存追问、默认采样回放和绕过采样器的压力测试。

[按原计划复测缓存替代](../docs/travelhub-plan-2026-12-21.md)记录三次冷启动、独立页面分组及相同远程判断的离线对照。[原始回答和计分](integration/travelhub-plan-2026-12-21.json)可从本机复现包的日志重新生成。

[跨页面复用](../docs/travelhub-transfer-2026-12-21.md)比较逐帧定位、单次复用和近期复用，[逐帧证据](integration/travelhub-transfer-2026-12-21.json)包含三组真实请求回答与本地复核路径。

[TravelHub 四组复测](../docs/travelhub-mac-2026-12-21.md)覆盖三座城市的 12 轮操作，以及控件复用、语义判断和连续运行实验。[逐轮证据](integration/travelhub-mac-2026-12-21.jsonl)保留实验配置、日志摘要和模型回答。原始录像位于测试机的 `runs/mac21/`。

## 2026-12-17

- [8 场景同源回放](streaming/README.md)中，EfficientStream BF16 的事件 F1 为 0.267，Qwen3.5 单帧为 0。
- [窗口流式回归](vision/README.md)运行 150 条。打开和改口各 0/30，重试 2/30，停止和保持加载各 30/30。
- [动态画面逐帧编码](cadence/README.md)短测更新 P95 为 257.8 ms，50 帧全部重新编码。
- [缓存淘汰回放](cadence/repaired/kv.jsonl)两遍各 46 片，每遍 4 次淘汰。

## 2026-12-16 历史记录

Mac16,11，Apple M4 Pro，64 GiB，macOS 15.5，Python 3.12.11。

## 采集与调度

| 证据 | 结果 | 输入与方法 |
|---|---|---|
| [上游读取器对照](reader.jsonl) | 1、4、5、8、10 FPS 的采样时间戳均相同 | 5 秒 30 FPS 的同一个 MP4，按 1 秒切片 |
| [合成回放](quote-mock.jsonl) | 输入 150 帧，采样 50 帧，25 个完整片段，队列丢片 0 | Mock 接口与调度 |
| [主屏](mac-watch-mock.jsonl) / [单窗口](window-watch-mock.jsonl) | 分别更新 25 次和 20 次 | 实机 ScreenCaptureKit 到 Mock，计时停止时包含尾片 |
| [离线对齐](changes.jsonl) | 30 个种子，30 次画面变化，误报与漏报均为 0 | 按变化所在片段评分 |
| [AppKit 真值](fixture-truth.jsonl) / [辅助组事件](fixture-assisted.jsonl) | 种子 0，进入 detail_B 并核对编号 | 使用 AppKit 控件 API，以呈现调用时间计时 |
| [失败记录](failures.jsonl) | 编解码噪声使逐像素哈希重复报告 | 改用 160×90 亮度图比较并补充回归样本 |

复现步骤见 [README](../README.md)。单窗口实测可执行 `uv run --extra macos python research/check_window.py`。

## EfficientStream-0.8B 连续推理

使用 BF16 权重、10 FPS 采样、200 ms 分片。种子 0 在 1100 ms 首次显示已加载。下面是[连续两次更新](efficientstream-two.jsonl)的原始读数。

| 片段 | 输入帧 | KV token 变化 | 已有循环状态层数 | 首 token | 更新耗时 | 输出 |
|---|---|---|---:|---:|---:|---|
| 800–1000 ms | 24、27 | 0 → 307 | 0 | 143.849 ms | 159.638 ms | Silence |
| 1000–1200 ms | 30、33 | 307 → 556 | 18 | 95.799 ms | 111.357 ms | Silence |

两次更新共用一个 MLX 会话，每次编码两张新帧。模型初始化耗时 0.465 秒。复现命令为 `uv run --extra mlx python research/quote_mlx.py`。

## 页面变化后的流式缓存 · 2026-12-17

[同帧对照脚本](../research/quote_cache.py)在 Chromium 录制一次 50 帧的报价页。两组使用 EfficientStream-0.8B 和相同指令，分别执行 25 次双帧更新，逐帧编码。唯一切换项是 `refresh_pages`。追问只追加文字，读取已有的流式状态，前后核对位置、轮次、KV 长度和 24 层状态抽样。[逐片输出](quote-cache-paired.jsonl)记录了输入摘要和时间戳。

| 页面切换处理 | 121 ms 追问 | 1208–1318 ms 片段的主动报告 | 4918 ms 追问 |
|---|---|---|---|
| 继续保留旧画面 | 加载中 | 已加载，按钮蓝色 | 正在加载，按钮灰色且不可用 |
| 比较后更新缓存 | 加载中 | 已加载，按钮蓝色 | 已加载，蓝色打开按钮可见，未明确回答可用性 |

刷新组在第 7 片先生成变化报告，再用同一片视觉特征、当前任务和本轮回复重建状态。KV 长度从上片的 1581 变为 360，末片为 4842。两组均只主动报告一次。

另一次[实时网页验证](quote-cache-live.jsonl)使用[在线采集脚本](../research/quote_web.py)，模型处理 1240–1321 ms 的片段时主动报告已加载。在第 6003 ms 采样后逐项追问，模型答出已加载、蓝色、可用，追问前后 KV 长度均为 5091。以上时间是画面采样时间。

```bash
.local/all/bin/python research/quote_cache.py
.local/all/bin/python research/quote_web.py
```

## 历史实验 · 五秒报价单视频

[模型记录](efficientstream-full.jsonl)与[视频](../fixtures/quote/web/quote.mp4)使用相同的 640×360 合成画面。模型从 150 帧中采样 50 帧，分 25 次更新，最后一帧位于 4.9 秒。

- 第 7 片（1200–1400 ms）报告 B 已加载、按钮变蓝，但混淆了报价编号和按钮名。这次更新生成 30 个 token，耗时 480.112 ms。其余 24 片静默。
- 视频结束后，模型沿用原缓存回答文字追问，错误地称页面仍在加载、按钮不可用。

当前 `research/quote_mlx.py --full` 使用页面刷新后的流式追问。

## 历史实验 · 浏览器单帧追问

Chromium 保持报价单页面打开。模型每 100 ms 接收一帧，5 秒后再读取当前画面。下表按实验顺序记录结果。

| 追问方式 | 结果 |
|---|---|
| [在原上下文追加新截图](efficientstream-web.jsonl) | 流式报告将“打开”误读成“已打开”。追问时误判为加载中、灰色。 |
| [用独立缓存读首尾截图](efficientstream-web-isolated.jsonl) | 正确区分加载状态和按钮可用性，漏答颜色。 |
| [分别询问状态、颜色、可用性](efficientstream-web-fixed.jsonl) | 21 ms 的首帧答为加载中、灰色、不可用。5090 ms 的末帧答为已加载、蓝色、可用。两次追问前后流式 KV 长度均为 6325。 |

[首次中断](efficientstream-web-interrupted.jsonl)和[第二次中断](efficientstream-web-memory-stop.jsonl)由[内存保护](../docs/design.md#统一内存保护)触发。

## AppKit 模型辅助动作

[四个场景的离线评分](fixture-actions.jsonl) 使用应用的呈现调用时间。模型输入为测试应用内容区位图，目标 10 FPS、每片 200 ms。应用接口复核、执行和验证。停止与改口通过计时器在 700 ms 调用对应按钮的处理函数。

| 场景 | 结果 | 事件与独立真值 |
|---|---|---|
| 种子 0，打开 B | 一次，652.0 ms 进入详情，700.1 ms 验证通过 | [事件](fixture-mlx.jsonl) / [真值](fixture-mlx-truth.jsonl) |
| 种子 3，改成 C | 仅 C 一次，651.4 ms 下发，699.9 ms 验证通过 | [事件](fixture-mlx-retarget.jsonl) / [真值](fixture-mlx-retarget-truth.jsonl) |
| 种子 2，停止 | 此后加载完成，零动作 | [事件](fixture-mlx-stop.jsonl) / [真值](fixture-mlx-stop-truth.jsonl) |
| 种子 1，加载失败 | 提示重试并暂停，零动作 | [事件](fixture-mlx-retry.jsonl) / [真值](fixture-mlx-retry-truth.jsonl) |

各场景运行一次，从 ready 呈现调用开始计时。种子 0 记录了进入详情的时间，后续版本在发送动作前另记 dispatch。[跨种子回归记录](vision/README.md)

12 月 21 日部分早期记录中，thread_id 和 turn_id 使用归档内一致的匿名编号，保留会话归属与轮次对应关系。
