# 系统 Chrome 与 Codex 内置浏览器对照 · 2026-12-21

**内置浏览器的指针位置很可能影响了上轮核验。** 在同一轮内，两个选项已经勾对，Terra 连续两次报告遮挡。只移开指针，Terra 就确认了结果，独立复核也通过了。Chrome 里还发现了另一个问题，单个勾选框的变化可能不足以触发像素检测。0.8B 组在这一题两次完成，基线两次停在第一步。

## Chrome 主测

各单元格是从首帧到确认完成或中止的秒数，不含模型加载。沿用[内置浏览器原题及评分](live-unseen-2026-12-21.md)。每题每组一次。按住宿 CAB、退款 ABC、招聘 BCA 执行。下方重复、扩容和移指针实验均单列。

| 任务 | A · Terra + 像素 | B · A + EfficientStream-0.8B | C · A + MiniCPM-o 4.5 |
|---|---:|---:|---:|
| 展开退款说明 | [通过 26.26](../benchmarks/integration/chrome-live-2026-12-21/01-A.jsonl) | [通过 27.78](../benchmarks/integration/chrome-live-2026-12-21/02-B.jsonl) | [输入前停止 10.17](../benchmarks/integration/chrome-live-2026-12-21/03-C.jsonl) |
| 填写招聘关键词 | [通过 35.68](../benchmarks/integration/chrome-live-2026-12-21/06-A.jsonl) | [通过 30.32](../benchmarks/integration/chrome-live-2026-12-21/04-B.jsonl) | [输入前停止 9.27](../benchmarks/integration/chrome-live-2026-12-21/05-C.jsonl) |
| 同时选整套住宿和出差，机票关闭 | [只完成第一项 17.99](../benchmarks/integration/chrome-live-2026-12-21/08-A.jsonl) | [通过 35.84](../benchmarks/integration/chrome-live-2026-12-21/09-B.jsonl) | [输入前停止 8.34](../benchmarks/integration/chrome-live-2026-12-21/07-C.jsonl) |
| 系统完成且页面独立核对通过 | 2/3 | 3/3 | 0/3 |
| Terra 调用 | 8 | 11 | 3 |

独立核对看到了退款正文的 7–10 个工作日，招聘字段 Robotics、All Departments、All Locations，以及整套、机票、出差三项分别为 1、0、1。基线住宿题停止时为 1、0、0。没有提交搜索或申请。提前中止导致调用减少，不能据此比较成本或速度。

## 重复住宿题

- [B 再测](../benchmarks/integration/chrome-live-2026-12-21/repeat-09-B.jsonl)用时 44.32 秒。两轮 B 共四次唤醒均来自 EfficientStream 的刷新，事件类型为 Silence，每轮四次 Terra 请求。刷新来源帧与回执帧相同或略早，Terra 使用的核验帧均晚于回执。可以确认刷新推动了下一步，无法从刷新本身判定模型读懂了勾选语义。
- [A 再测](../benchmarks/integration/chrome-live-2026-12-21/repeat-08-A.jsonl)仍只选中第一项，19.44 秒结束。两轮 A 都收到输入回执，后续六秒未收到唤醒。两轮都没走到最终确认。不能据此推断改用 Chrome 就能解决所有核验问题。
- [C 再测](../benchmarks/integration/chrome-live-2026-12-21/repeat-07-C.jsonl)仍在首次输入前停止。四轮原配置仅收到 17–18 个可用回调，采集队列每轮满 3–5 次，首次输入前触发画面有效性保护。错误消息合并了画面过期、前后差异等条件，单靠该消息无法定位分支。

## 采集队列诊断

[采集代码](../src/helljumper/platforms/macos/capture.py)在队列满时记一次缺口，此后即使收到屏幕静止通知，也要等到完整画面才能恢复。这可能使静止网页的可用帧时间停滞。隔离复制 src，仅将 Python 采集队列从 3 调到 12，保持 ScreenCaptureKit 配置、帧率、模型等待队列、过期保护和判分不变。三次采集队列满均为 0，均能发出首次点击。

| C 组独立诊断 | 结果 | 采样 / 已处理 / 被程序替换 |
|---|---|---:|
| [退款](../benchmarks/integration/chrome-live-2026-12-21/queue12-03-C.jsonl) | 通过，24.87 秒 | 99 / 14 / 83 |
| [招聘](../benchmarks/integration/chrome-live-2026-12-21/queue12-05-C.jsonl) | 通过，33.04 秒 | 132 / 18 / 112 |
| [住宿](../benchmarks/integration/chrome-live-2026-12-21/queue12-07-C.jsonl) | 第一项已勾上，未唤醒，15.01 秒 | 60 / 9 / 49 |

每轮另有 2 个样本未决。41 次模型更新全部为监听。C 采用 MiniCPM-o 4.5 MLX 4-bit 权重、OpenBMB 官方全双工流程、Torch MPS 执行，纯视频输入。结果支持先处理程序的采集积压，不能把主测 0/3 归因于模型能力。未改项目默认队列。

## 内置浏览器指针对照

1. [A 点击后立即移开](../benchmarks/integration/chrome-live-2026-12-21/iab-immediate-08-A.jsonl)时，两项均正确，但第二次没唤醒。改成先等 Terra 报告遮挡再移开，[A 这轮](../benchmarks/integration/chrome-live-2026-12-21/iab-delayed-08-A.jsonl)在第一次勾选后就没唤醒，未执行移动。上轮像素检测总能率先唤醒的现象没有稳定复现。
2. [B 同一轮干预](../benchmarks/integration/chrome-live-2026-12-21/iab-delayed-09-B.jsonl)中，Terra 先选出差再选整套，恰好与上轮相反。两次均由像素唤醒。第 186 和 271 帧均报告最后点击的整套选框被挡住。观察到首次 WAIT 后，测试方通过内置浏览器将指针移到视口边缘 `[3,3]`，没有再次点击或反馈答案。第 333 帧判断完成，第 400 帧独立复核通过。移动前后浏览器读数都为 1、0、1。此项含人工干预，不计入自主完成率。
3. 上轮最后点击出差，Terra 报告出差被挡。这次换了点击顺序，被报告遮挡的目标随之改变。结合移开后恢复，指针停留或悬停效果很可能参与了失败。系统光标采集已关闭，未独立区分内置浏览器绘制的指针和悬停样式。后续宜分别评估遮挡恢复和小变化漏检，不能只靠移动指针解决两个问题。

## 实现与审计

- 系统 Google Chrome 159.0.8154.112 独立窗口 21046，视口 1527 × 1243，窗口相对裁剪 `1 88 1510 1228`。内置浏览器窗口 14976，视口 1527 × 1235，裁剪 `1034 96 1510 1228`。两者都取网页左上角内缩 1 点的相同范围，模型输入均为 1280 × 1041。浏览器、输入方式和视口总高度存在差异。Chrome 采用原生应用点击与键入，同页重测时重新加载并核对初值。书签栏已经恢复，临时窗口及测试服务已关闭。
- 使用同一 TravelHub 兼容构建和 ScreenCaptureKit 窗口流，不保存图像或视频。离线模型持续接收流，Terra 每次读取一张内存关键帧。后台内置浏览器仅作 Chrome 测试的本地回执中转。原生浏览器状态用于地址保护、初值与结果核对，不向模型提供控件、坐标或答案。
- [题面](../research/live_unseen.json)、[测试程序](../research/live_unseen.py)、提示和像素检测等六项哈希与上轮一致。日志中 live_unseen.js 是原程序固定记录的参考脚本哈希。Chrome 实际使用的原生动作转发已整理为[独立函数](../research/live_chrome.js)。按[原运行方法](live-unseen-2026-12-21.md)替换窗口和区域，每轮重置网页并调用 `runChrome(chrome, relay, '04-B', '/careers', 'Robotics')` 等对应参数。扩容实验单独用复制的 src 置于 PYTHONPATH 首位。
- [首次 07-C](../benchmarks/integration/chrome-live-2026-12-21/07-C-invalid.jsonl)在采集前连接中断，0 次调用。[首次 04-B](../benchmarks/integration/chrome-live-2026-12-21/04-B-invalid.jsonl)发出首个提案后回执中断，1 次调用。两次均保留并从初态补测。计入中断时主测尝试为 A 2/3、B 3/4、C 0/4。全部 20 份日志共 46 次 Terra 调用，已移除会话和请求标识。[归档测试](../tests/test_chrome_live_archive.py)只验证记录一致性。工程测试 80 项通过，跳过另开窗口和写临时视频的两项。
