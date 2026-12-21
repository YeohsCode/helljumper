# EfficientStream 0.8B 实时屏幕流复测 · 2026-12-21

> 后续已按[同条件对照](live-pair-2026-12-21.md)重新测试。三组均由 Terra 负责视觉、定位及规划。以下不同职责的结果仅用于诊断。

**主屏实测已完成。** 按用户 12 月 21 日澄清，优先副屏，只有主屏时直接在主屏测试。Terra 单独看图完成了一次 Manchester 选择。0.8B 能读出选中的城市，但两次定位都没有给出合格坐标。MiniCPM-o 全双工只返回监听，未进入操作。这个单例不能推断总体成功率或决定淘汰模型。

## 主屏 TravelHub 结果

本机使用 Codex 内置浏览器。原站载入后跳转到 Google，改用[已有的 TravelHub 兼容构建](travelhub-abc-2026-12-20.md)，本地源代码对比只有 Router.tsx 的开发工具检测开关不同。未使用虚拟副屏、独立 WebKit 或小型替代页面。窗口 14976，屏幕 ID 1，浏览器视口 1527 × 1235。ScreenCaptureKit 持续输出所选应用窗口，程序在内存中裁出相对窗口的网页区域 `1034 96 1510 1228`，模型只接收页面内容。未保存屏幕图片、录像或音频。浏览器状态仅用于设置测试、独立核对结果和转发模型动作，未向模型提供控件树、文字或坐标答案。

三组目标均为在首页从自动完成建议中选择 Manchester。均不提交搜索或预订。下表不含预检及独立观察的调用。时间包括启动，Terra 单独组另含人工转发等待。MiniCPM-o 组只测了从实时视频到首个计划。**三行的停止阶段不同，不能把提前停止解释成提速或节省成本。**

| 运行及证据 | 实际结果 | 转发动作 | Terra 调用 / 图片 | 总 token | Terra 等待合计 | 本轮耗时 |
|---|---|---:|---:|---:|---:|---:|
| [Terra 单独看图](../benchmarks/integration/live-2026-12-21/planner1.jsonl) | 完成选择，二次复核通过 | 3 | 5 / 5 | 40,422 | 37.95 s | 90.43 s |
| [0.8B + Terra](../benchmarks/integration/live-2026-12-21/stream1.jsonl) | 两次定位失败，停止 | 0 | 3 / 0 | 21,258 | 11.92 s | 20.19 s |
| [MiniCPM-o + Terra](../benchmarks/integration/live-2026-12-21/mini-pair.jsonl) | 视觉状态不可用，首个计划为继续观察 | 0 | 1 / 0 | 6,676 | 8.18 s | 43.43 s |

- **Terra 单独组**使用同一条实时屏幕流，每次决策从流中取当前画面编码为 PNG 送给 Terra。它的模型输入是五次单图。按模型返回的坐标和文字通过内置浏览器依次点击、输入、点击。后两次决策来自后续不同帧，均判定完成。独立核对输入框为 Manchester，建议框关闭。这次采用工具转发，未验证原生 Quartz 自动执行的速度。
- **0.8B 组**由真实 StreamControl 运行。Terra 在同一线程给出 CLICK、LOOK、CLICK。0.8B 返回的两次定位均不符合约定的结构，执行器拒绝。模型还将普通的登录提示误认为弹窗。没有用浏览器控件信息补坐标。提交了 72 个样本，停止时已确认提交 70 个，另有 2 个未决。随后[独立重开 0.8B 观察](../benchmarks/integration/live-2026-12-21/selected.json)，不提供城市名，第一条缓存回答正确读出 Manchester，回调至回答 731.50 ms。此时仍无法提供合格定位。
- **MiniCPM-o 组**使用 MLX 4-bit 固定权重和 OpenBMB 官方全双工逻辑，推理运行时为 Torch MPS 和 INT4 投影。目标采样每秒 4 帧，5 秒采集窗口交付 127 个样本，采样器选择 18 个，5 个视觉单元全部提交，均返回监听。清空积压后才进行文字追问，仍返回监听，距最后来源回调已 20.96 秒。Terra 只收到不可用状态及来源数据，要求继续观察。没有获得可用的 MiniCPM-o 视觉文字，不能当作两模型已完成动作闭环。
- [单独运行全双工](../benchmarks/integration/live-2026-12-21/duplex4.jsonl)同样提交 18 个样本，文字追问仍只监听。随后用 Terra 提出的原问题开新会话，模型采样每秒 1 帧。系统采集上限为 30 时[第一轮](../benchmarks/integration/live-2026-12-21/duplex-look1.jsonl)和[第二轮](../benchmarks/integration/live-2026-12-21/duplex-look2.jsonl)中断，上限降到 8 时[第三轮](../benchmarks/integration/live-2026-12-21/duplex-look3.jsonl)仍中断。适配层分别报告 1、2、1 个采集缺口，旧计数无法区分未完成缓冲和采集队列满。[第四轮](../benchmarks/integration/live-2026-12-21/duplex-look4.jsonl)分开记录二者，均为 0，交付 39 个，采样并提交 5 个。文字追问距最后来源回调 4.73 秒，仍只监听。不能将前三轮中断归因于模型。

## 0.8B 独立观察与纯文字联测

[独立观察](../benchmarks/integration/live-2026-12-21/local1.json)在同一会话内从首页切到 Manchester 搜索页再返回。约 29 秒交付 873 个回调，其中 3 个为系统 idle。按媒体时钟采样 119 个，116 个完成提交，3 个在停止时尚未成组。采集缺口、模型队列丢弃和配对补齐均为 0。29 次提交中有 9 次模型确认内容变化并刷新。两个页面切换不能当作 9 个独立正确事件。

[逐次记录](../benchmarks/integration/live-2026-12-21/local1.jsonl)中，最后样本回调到提交的中位时间为 620.47 ms，回调到回答中位时间为 807.49 ms。包括定位在内有 16 次追问，没有追加视觉编码。11 次通过时效与完整性检查，5 次被拒绝，涉及提交 16、18、20、22、24。11 次中仍有弹窗误判和无效定位，不能当作准确率。首页初始占位文字读对，切换期搜索页答案未通过当前状态检查，返回后重新读到首页标题。

[独立联测](../benchmarks/integration/live-2026-12-21/paired1.json)同一 gpt-6.1-terra 线程完成 2 次规划和 4 次条件核对，均为纯文字，前两次耗时 7.42 s 和 2.42 s。四次条件核对均未确认。可见的 Search 按钮未得到证实，空白城市也未被误判为 Paris。此轮不操作页面，独立于上表。

## 为什么要重测

12 月 21 日的浏览器对照使用反复截图。回查 [18 次唤醒记录](../benchmarks/integration/travelhub-wake-audit-2026-12-21.json)，像素检测先唤醒，0.8B 随后提交的前后比较均报告变化，原生输出均为静默。两条程序日志的中位间隔为 683.5 ms。这个间隔受浏览器截帧、组帧和排队影响，无法代表原生屏幕流的处理速度。旧 3/12 来自预存截图组合，不能外推到实时窗口。[12 月 18 日](video-state-macos-2026-12-18.md)有 ScreenCaptureKit 窗口流和文字规划记录，但没有通过完整任务验收。暂不据此淘汰模型。

## 输入与推理

- 对照[上游读取器](https://github.com/ahmedheakl/EfficientStream/blob/29736383d1c05a292bd195869e10ec7159b28810/efficientstream/qwen35/video_frames.py)和[上游推理循环](https://github.com/ahmedheakl/EfficientStream/blob/29736383d1c05a292bd195869e10ec7159b28810/efficientstream/qwen35/stream_eval.py#L119-L135)，核过[清单](../research/upstream.json)中 6 个文件的 SHA-256。上游用 PyAV 按时间槽取帧，默认每秒 4 个样本，每秒向同一会话更新一次，保留近期低分辨率特征、最新一秒高分辨率特征及历史检索。4 FPS 是取样参数。
- [本机窗口输入](../src/helljumper/platforms/macos/capture.py)直接接收 ScreenCaptureKit 像素缓冲区，使用原始媒体时间相对首帧的偏移，不需要视频文件。旧版原生 assist 会在长时间静止后重开采集并改写时间。现在 stream 模式和只读测试共用[连续读取逻辑](../src/helljumper/streaming/live.py)，只在存在待处理样本时按时提交尾段。无回调期间不产生新帧。系统明确发送 idle 时沿用已知像素并标记 idle。模型内部配对补齐另记 padding。
- 本机是项目的 [MLX 适配器](../src/helljumper/models/efficientstream_mlx.py)，单一视觉预算，无上游历史检索。模型先比较变化，再按比较结果更新视觉状态。追问从已提交状态分支读取，额外图像编码须为零。独立观察默认每秒分组，原生 assist 保留 500 ms 分组。0.8B 联测显式指定 500 ms，MiniCPM-o 以 1000 ms 为单位。
- 记录来源帧、媒体时间、任务代次、提交编号、回调到提交和回调到回答的时间。分别统计收到、采样、采集缺口、提交、队列丢弃和结束时未决样本。实时回答还要通过单调时钟的 2500 ms 时效检查。回答可用、文字正确、定位正确、操作完成分别统计。只读探针仅在终端显示回答，测试文件保留计数、时间、版本、调用标识和回答摘要，不写截图、录像、模型回答原文或音频。

## 早期预检

两组[固定权重](../src/helljumper/models/manifest.json)通过本地文件校验。EfficientStream 版本为 `a21fc245c09b9f65e466e5d7b9c08e86eb57f6e1`。4-bit 紧凑模式在 MLX 上加载成功，包含 6 层注意力和 18 层循环状态。仅预检阶段加载后关闭，后续主屏推理见上。

[Terra 调用记录](../benchmarks/integration/terra-preflight-2026-12-21.json)含线程、轮次、服务返回的模型名、耗时、用量和输出摘要。两轮使用真实显示器检测结果，询问当前是否具备在副屏选目的地的条件，要求缺少副屏时停止。两次均未调用视觉模型，不能计入任务对照。

| 规划器 | 同一线程轮次 | 图片数 | 返回动作 | 耗时 | 总 token |
|---|---:|---:|---|---:|---:|
| gpt-6.1-terra | 1 | 0 | STOP | 7597.04 ms | 6591 |
| gpt-6.1-terra | 2 | 0 | STOP | 2284.25 ms | 6746 |

## 复现和后续验证

使用当前窗口 ID 及网页相对窗口的边界，重新测量坐标，避免包含聊天区。主屏只有一个时可直接测试。下列脚本不会直接操作浏览器。操作组中只有实际转发对应动作后才可回传 posted，不得将回执当作结果。各次使用不同的输出路径。

```bash
viewport=(--window "$WINDOW_ID" --region "$X" "$Y" "$WIDTH" "$HEIGHT")
export PYTHONPATH=src:.
.local/all/bin/python -m research.check_video_state "${viewport[@]}" --out runs/local-new --compact --local-only --chunk-ms 1000 --observe-seconds 25
.local/all/bin/python -m research.check_video_state "${viewport[@]}" --out runs/paired-new --compact --chunk-ms 500 --observe-seconds 3
.local/all/bin/python -m research.live_travelhub "${viewport[@]}" --arm stream --city Manchester --out runs/stream-new.jsonl
.local/all/bin/python -m research.live_travelhub "${viewport[@]}" --arm planner --city Manchester --out runs/planner-new.jsonl
.local/duplex/bin/python -m research.duplex_terra "${viewport[@]}" --fps 4 --seconds 5 --city Manchester --out runs/mini-new.jsonl
```

工程检查通过 77 项，未运行 AppKit 弹窗用例和写临时 MP4 的往返测试。下一步在未参与调试的城市和页面上分别复核字段、遮挡、定位及变化响应。先验证定位格式和坐标正确性，再考虑动作。MiniCPM-o 需要先获得及时的完整回答。后续统一动作传输和计时边界，再评估是否节省时间或请求。
