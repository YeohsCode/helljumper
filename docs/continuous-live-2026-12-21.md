# 持续观察能帮 Terra 完成什么任务 · 2026-12-21

[OpenAI 的 Skydive 说明](https://openai.com/index/meet-skydive/)确认执行动作期间模型持续接收桌面视频。Helljumper 的目标是用本地模型持续观察 Mac 屏幕，让规划器及时得到操作后的有效画面。本轮只检验其中的变化检测和唤醒环节。

**0.8B 在一题上补到了像素漏检，固定延时复看也补到了。** 两组同为 3/3，各用 11 次 Terra，0.8B 组共用 95.09 秒，延时组 90.36 秒。每题每组仅一次，无法据此判断总体速度差异。另有实测表明，输入光标闪烁也会触发 0.8B 刷新。暂时保留对照，不能据此次结果认定本地模型降低了远程成本。

## 三道新题，系统 Chrome

每格链接到该轮完整事件，耗时从第一次窗口回调算至结束，不含加载。A 用像素变化唤醒，B 在 A 上增加 EfficientStream-0.8B，T 在 A 没触发时于回执满 1 秒后复看一次。三组都由 gpt-6.1-terra 负责定位、规划和独立核验。

| 页面目标 | A · 像素 | B · 像素加 0.8B | T · 像素加定时复看 |
|---|---:|---:|---:|
| 从访客切换到合作方，其他字段留空 | [页面正确，超时 14.63 秒](../benchmarks/integration/continuous-live-2026-12-21/01-A.jsonl) | [通过 26.60 秒](../benchmarks/integration/continuous-live-2026-12-21/02-B.jsonl) | [通过 25.76 秒](../benchmarks/integration/continuous-live-2026-12-21/03-T.jsonl) |
| 输入 chargebacks，展开匹配主题，停在文章标题 | [通过 38.36 秒](../benchmarks/integration/continuous-live-2026-12-21/06-A.jsonl) | [通过 44.59 秒](../benchmarks/integration/continuous-live-2026-12-21/04-B.jsonl) | [通过 40.51 秒](../benchmarks/integration/continuous-live-2026-12-21/05-T.jsonl) |
| 展开有关尊重与诚实沟通的社区规则 | [通过 28.75 秒](../benchmarks/integration/continuous-live-2026-12-21/08-A.jsonl) | [通过 23.90 秒](../benchmarks/integration/continuous-live-2026-12-21/09-B.jsonl) | [通过 24.09 秒](../benchmarks/integration/continuous-live-2026-12-21/07-T.jsonl) |
| 页面达到目标 / 系统核验通过 | 3/3 · 2/3 | 3/3 · 3/3 | 3/3 · 3/3 |
| Terra 请求 / 总 token | 9 / 72,751 | 11 / 88,911 | 11 / 88,935 |

- [题目、顺序和评分](../research/continuous_tasks.json)在运行前确定，九份配置的七个文件摘要一致。看过站点可用控件，未针对目标预跑、编写定位或调提示。依次为 ABT、BTA、TAB。独立读数依次为 Guest 0、Partner 1，筛选值准确且主题只余 Payments & Invoicing 并显示 Handling chargebacks and disputes，最后一页同时出现 Respect and dignity 和 Honest communication。未提交表单或打开文章。页面核对结果由测试方记录，未送入模型。
- 角色切换时，A 在回执后 6 秒内无唤醒，少做了两次请求。B 持续接收画面，第 21 次提交用到帧 119 和 122，比较结果 Yes，额外视觉调用 0，事件为 Silence。缓存刷新在回执后 441 毫秒触发了复看。回执时最新帧是 124，Terra 下次读帧 136，独立确认用帧 216。T 的定时复看在回执后 1,046 毫秒触发。这里只能说明刷新帮助继续了流程，角色值仍由 Terra 读取。
- 另外两题每组四次动作全部由像素先触发。B 三轮共 187 次提交、374 个已处理采样、38 次 Yes 刷新，其中帮助页占 35 次。仅一次刷新成为首个唤醒源。B 三轮内的 generation 均为 1，无调度器替换记录。每轮各用一个持续的本地会话。
- 唤醒与回执异步。变化可能在驱动返回前被观察到，因此日志中有负的 from_ack_ms。所有组都等到回执之后的新回调，且距触发已超过 450 毫秒才复读。完成要求两次 DONE 和不同来源帧。A 提前中止的成本不宜拿来做等成功率的比较。

## 只改变输入框焦点

[独立窗口观测程序](../research/live_quiet.py)在内置浏览器的合作方帮助页记录 2 秒基准，再观察 12 秒。保持页面静止，整个观测过程无输入、无远程请求。按来源帧在基准帧之后的提交统计。

- [未聚焦](../benchmarks/integration/continuous-live-2026-12-21/empty.jsonl)没有画面差异或刷新。[空输入框已聚焦](../benchmarks/integration/continuous-live-2026-12-21/focused.jsonl)有 24 次像素变化，约每半秒一次，差异范围始终为同一处 8×25 像素，符合插入光标闪烁。23 次模型提交全部刷新。记录的是页面刷新，唤醒只取首个信号。
- 追加旁路诊断。用整幅画面的 SHA-256 在内存中比较，基准集合含最后一个画面和至少两次分开出现的画面。只记录模型提交对应末帧是否重现，不改模型、缓存、唤醒策略或题目。没有按位置、尺寸或页面名称筛选。
- [重复聚焦](../benchmarks/integration/continuous-live-2026-12-21/shadow-focused.jsonl)的 23 次刷新全部命中已见画面。[输入 tax](../benchmarks/integration/continuous-live-2026-12-21/shadow-edit.jsonl)前的 7 次也全部命中，输入后的首次刷新保留。[切换角色](../benchmarks/integration/continuous-live-2026-12-21/shadow-toggle.jsonl)的唯一刷新同样保留，当时还移动了指针。两项变化由测试方施加，仅用于测量。输入后光标换位，原基准无法区分后续 16 次刷新中哪些属于新干扰。真实任务也可能合法回到旧状态，不能直接丢弃所有重复帧。

## 采集积压与原题回归

[采集器](../src/helljumper/platforms/macos/capture.py)保留默认队列容量 3。满队列时略去静止通知不再增加内容缺口。新完整帧到达时清理积压，逐一计入实际丢失的完整画面，保留最新画面。缺口后仍须等完整帧恢复。另将消费端先判空再读取改为直接非阻塞读取并处理空队列，避免清理队列时竞争。此最后一项在主测后改动，后续五次纯观测使用了新版。

[真实采集压力记录](../benchmarks/integration/continuous-live-2026-12-21/pressure.json)来自[并行读取](../research/live_pressure.py)同一 Chrome 窗口，每轮暂停消费 800 毫秒，共 12 轮，期间从争议表单转到合作方帮助。容量 3 共满 68 次，略去静止通知 71 条、完整画面 1 张，有一次 capture_dropped_1。容量 12 没有丢弃。两路都记录到两次变化并持续收到新时间戳。此实验没有规划或输入执行器。

[上次 Chrome 主测](chrome-live-2026-12-21.md)的 MiniCPM-o 三轮都在第一次输入前停止。修正后以原容量在系统 Chrome 重跑。模型为 MiniCPM-o 4.5 MLX 4-bit 权重、OpenBMB 官方全双工流程、Torch MPS 执行，输入仅含视频。

| 原题 | 结果 | 略去静止通知 / 丢失完整画面 | 采样 / 已处理 / 被调度器替换 / 结束未决 |
|---|---|---:|---:|
| [退款](../benchmarks/integration/continuous-live-2026-12-21/recovery-03-C.jsonl) | 显示 7–10 个工作日，通过 23.81 秒 | 28 / 0 | 95 / 14 / 79 / 2 |
| [招聘](../benchmarks/integration/continuous-live-2026-12-21/recovery-05-C.jsonl) | Robotics 和两个 All，通过 38.86 秒 | 64 / 0 | 148 / 22 / 124 / 2 |
| [住宿](../benchmarks/integration/continuous-live-2026-12-21/recovery-07-C.jsonl) | 仅勾上整套，未唤醒，17.03 秒 | 26 / 0 | 67 / 10 / 56 / 1 |

46 次全双工提交全部处于监听状态。通过两题的三次唤醒均来自像素检测。采集恢复后，程序在推理等待队列仍替换了 259 个样本。此结果没有验证 MiniCPM-o 能主动报告小变化。

内置浏览器另测[点击后移开指针](../research/live_unseen.js)，默认关闭。第一次[移入滚动条区域](../benchmarks/integration/continuous-live-2026-12-21/park-09-B.jsonl)导致驱动失败，首个点击已生效，没有回执。改为按内容宽度计算位置后，[重跑住宿题](../benchmarks/integration/continuous-live-2026-12-21/park2-09-B.jsonl)两次由 0.8B 刷新唤醒，4 次 Terra 调用，47.24 秒完成，整套、机票、出差读数依次为 1、0、1。单次通过不能区分指针遮挡与悬停样式的影响。

## 运行方式与范围

使用主屏 [TravelHub 兼容构建](travelhub-abc-2026-12-20.md)。[驱动](../research/live_chrome.js)在 CUA 中分步执行，校验页面、输入范围和动作时效，执行模型给出的归一化坐标。Chrome 网页裁剪为窗口内 (1,88,1510,1228)，输出 1280×1041。内置浏览器只负责 Chrome 组的本机回执。独立指针实验和干扰实验直接观察内置浏览器。

[实验入口](../research/live_unseen.py)使用 [实时流程](../research/live_pair.py)。ScreenCaptureKit 持续传入内存，回调上限 12 FPS，本地采样每秒 4 个时槽，EfficientStream 每 500 毫秒分块。Terra 每请求读取一张内存关键帧。44 次返回的模型标识均为 gpt-6.1-terra，主测 31 次、回归 8 次、指针实验 5 次。归档前检查请求 ID 无重复，然后移除会话与请求 ID。未保存截图或视频。[权重及校验值](../src/helljumper/models/manifest.json)与各日志首行 revision 对应。[归档检查](../tests/test_continuous_live_archive.py)只检验记录的一致性。

下一步在新的页面和不同输入控件中对照定时复看，分别测无效点击、真实回退、短暂提示和光标换位。先验证重复画面是否可以安全地减少无效复看。继续要求后续视频确认，不让刷新信号直接授权下一步动作。此次没有改变原生 assist 的默认规划路径。
