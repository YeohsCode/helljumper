# TravelHub 三道新题 · 2026-12-21

**三组各有 3/3 次页面达到目标，2/3 次系统自行确认完成。** 15 次操作均由像素先唤醒。加入任一离线观察器都没有提高本轮确认率或减少 Terra 调用。试验仅覆盖两页新界面和一页熟悉界面上的三个短任务，每个组合仅测一次，不能推断其他任务的泛化成绩。

## 结果

下表为从首帧回调到确认或停止的秒数，包含输入转发，排除冷加载。链接指向每一轮的真实决策和事件。页面结果由运行结束时的内置浏览器状态独立核对。任务完成还要求 Terra 在后续视频帧上给出完成证据，并由另一次无动作历史的请求复核。

| 新任务与实际页面结果 | A · Terra + 像素 | B · A + 0.8B | C · A + MiniCPM-o | 系统确认 |
|---|---:|---:|---:|---|
| 帮助中心展开退款到账说明，正文出现 7–10 个工作日 | [29.19](../benchmarks/integration/unseen-live-2026-12-21/01-A.jsonl) | [27.57](../benchmarks/integration/unseen-live-2026-12-21/02-B.jsonl) | [24.03](../benchmarks/integration/unseen-live-2026-12-21/03-C.jsonl) | 均完成 |
| 招聘关键词 Robotics，部门和地点都为 All，未提交 | [37.05](../benchmarks/integration/unseen-live-2026-12-21/06-A.jsonl) | [34.61](../benchmarks/integration/unseen-live-2026-12-21/04-B.jsonl) | [27.90](../benchmarks/integration/unseen-live-2026-12-21/05-C.jsonl) | 均完成 |
| 住宿偏好整套、机票、出差三项依次为 1、0、1 | [59.87](../benchmarks/integration/unseen-live-2026-12-21/08-A.jsonl) | [63.39](../benchmarks/integration/unseen-live-2026-12-21/09-B.jsonl) | [56.98](../benchmarks/integration/unseen-live-2026-12-21/07-C.jsonl) | 均未确认 |
| 三题平均耗时，含失败 | 42.04 | 41.86 | 36.30 | |
| 其中等待 Terra，含传输 | 39.69 | 39.23 | 33.67 | |
| 剩余用时 | 2.35 | 2.62 | 2.63 | |
| 另计平均加载 | <0.01 | 1.92 | 10.78 | |
| Terra 请求数 / 总 token | 14 / 113,367 | 14 / 113,403 | 14 / 113,373 | |

C 的平均用时比 A 少 5.73 秒，等待 Terra 少 6.02 秒，其他环节多 0.28 秒。没有观察到 C 提前唤醒，不能把时间差归因于 MiniCPM-o。各组调用数由模型动作决定，本次分别为 3、4、7 次。观察器只有唤醒权限，无法直接代替远程核验。

## 未完成的原因

三组在第二次勾选后均收到像素信号。Terra 接下来连续五次返回 WAIT，均指出指针遮挡出差选框，耗尽七次规划额度，未进入独立复核。15 次 WAIT 共占 126.07 秒和 122,033 token。浏览器独立读数三次都显示勾选正确。[采集配置](../src/helljumper/platforms/macos/capture.py)关闭了系统光标。没有保留画面，无法区分浏览器绘制的指针或其他视觉误判。可以确定的问题是当前决策循环接受重复 WAIT，却没有采取改变可见性的动作。

下一轮可独立对照通用的遮挡恢复策略，保留当前阈值，比较自动确认率、错误完成和重复请求数。本轮三题从此作为回归题，后续验证泛化须另选题目。

## 设计与偏差

- 选题前查阅此前报告和代码，并只读查看 TravelHub 上可用的控件。未预跑目标、预设坐标或手写动作序列。帮助和招聘页未见参与调试的记录，住宿首页此前用过，组合目标是新的。这是项目内未针对性调过的题，无法判断模型预训练时是否见过这些页面。
- [题面、初始路径、评分与顺序](../research/live_unseen.json)在首轮前固定，SHA-256 为 `06267406853faeb24409d137abbe4d2b892f21d66078516a80b25f7358b3f9ac`。十次尝试的六项文件哈希一致。模型只收到目标、通用边界、当前关键帧、模式及已有操作。评分条件和网页结构均未传给模型。浏览器只按模型给出的坐标转发，文字输入限于题面允许的值。
- [首次 A 尝试](../benchmarks/integration/unseen-live-2026-12-21/01-A-invalid.jsonl)采集了后台回执页的 waiting 状态，未发生操作，42.27 秒、7 次请求。校正前台标签后原题补跑。实际有效顺序为 BCA、BCA、CAB，首题偏离计划 ABC。若把工具失败也计入，A 为 2/4 次确认，B、C 各 2/3，合计 49 次请求。所有失败均保留。
- [上一轮](live-pair-2026-12-21.md)目的地索引和文字计划限定了城市选择步骤。本轮[测试程序](../research/live_unseen.py)统一使用仓库已有的[通用视觉决策提示](../src/helljumper/harness/decision.py)，Terra 在一轮视觉请求中定位并选择一步动作。最多四次输入、七次规划和一次独立复核。后续画面取自回执之后。保留[相同的唤醒机制](../research/live_pair.py)和 450 ms 稳定等待。不同轮次的耗时不能直接对比。原生 assist 未改动。

## 实时流与复现

主屏 Codex 内置浏览器运行 [TravelHub 兼容构建](travelhub-abc-2026-12-20.md)。ScreenCaptureKit 持续采集，上限每秒 12 帧，模型采样器每秒 4 个时槽。离线观察器持续接收流，Terra 通过 stdio 接收内存中的单张关键帧。未保存截图或视频。42 次有效调用均回报 gpt-6.1-terra，图片输入数均为 1。归档移除了会话和请求标识。离线权重版本见各日志首行及[校验清单](../src/helljumper/models/manifest.json)。

- B 使用紧凑模式 EfficientStream-0.8B。504 个采样中 496 个完成提交，队列丢弃 0 个。248 次更新均为 Silence，其中 64 次刷新。按来源帧对齐，五次动作后首个来源不早于像素信号的刷新晚 622–893 ms，中位数 695 ms。刷新并不证明读懂操作结果。
- C 使用 MiniCPM-o 4.5 MLX 4-bit 权重和 OpenBMB 官方全双工逻辑，Torch MPS 执行，纯视频输入。405 个采样中 61 个提交，338 个等待样本被程序替换，6 个停止时未决。61 次都返回监听。另有采集队列满 115 次。这里只能说明当前程序和硬件组合的处理情况。

在可见测试标签打开本机 18523 站点，另用后台标签连接 18524 回执页。启动前确认前台确为站点。按现场布局调整窗口与裁剪。每轮使用新目录，C 使用 .local/duplex/bin/python。

```bash
PYTHONPATH=src:. TOKENIZERS_PARALLELISM=false .local/all/bin/python -m research.live_unseen \
  --run 01-A --window 14976 --region 1034 96 1510 1228 --out runs/unseen-new/01-A
```

在内置浏览器 REPL 运行[转发函数](../research/live_unseen.js)，例如 `await runUnseen(hub, relay, visibility, '01-A', '/help')`。招聘题第六参数传入 `'Robotics'`。结束后独立核验题面要求的状态。[归档测试](../tests/test_live_unseen_archive.py)只检查日志与配对一致性。工程测试 79 项通过，跳过会另开窗口和写临时视频的两项。
