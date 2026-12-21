# Skydive 公开研究和开源更新 · 2026-12-21

截至北京时间 12 月 21 日中午。[此前的时序笔记](skydive-live-2026-12-21.md)列了 7 个外链，按发布方归为 OpenAI、OttoOps、Jarvis Arc、Tahir 四组。[12 月 17 日的对照](skydive-freefall.md)还分析了 walidboulanouar/freefall。旧笔记能证明引用了哪些页面，无法还原逐篇通读记录。

本轮按实际核对相关正文的页面计数。下列 14 份材料含官方说明 1 份、第三方协议与架构文档 5 份、项目发布及工程材料 8 份。相同页面的不同访问方式只计一次。导航索引、搜索摘要和媒体转述不计。未自行反编译客户端，也没有复现第三方性能数字。

## 与本机结果最相关的发现

1. **指针可能影响观测和执行。** ThinkFlowLab 记录过驱动绘制的指针遮住目标，也测到打开叠层后 105 次点击中 43 次超过 300 毫秒，关闭时超时限的有 0 次。这是点击耗时数据。我们的[内置浏览器干预](chrome-live-2026-12-21.md)测的是最终状态核验，两者不能直接合并。系统光标、驱动叠层、网页悬停样式需要分开控制。见第 8、9 项。
2. **先核实本地模型何时真正参与。** ThinkFlowLab 在 M5 Mac 上测移动蓝色方格，应用路径三轮每分钟命中 140、138、139 次，远程请求 3、2、2 次。它把重复定位和点击交给本地 GUI-Actor-2B。作者同时说明三个系统的日常演示都未调用该模型的两个工具。我们目前让 0.8B 参与唤醒，Terra 定位并确认，职责和计量单位都不同。见第 7–9 项。
3. **同一版本存在互相冲突的解释。** 两份研究都涉及 macOS 26.1213.1002518。Skydive-Research 将 768 和 2048 解释为常规和精看两档画面预算，并描述视频内带两条 SEI 元数据。Jarvis Arc 将 2048 和 768 分别解释为主屏和副屏预算，称发布版没有发出这种 SEI，帧时间由 RTCP 映射。可以确认有持续画面和动作时序，具体编码与服务端缓存方案仍需独立验证。采集帧率和模型处理帧率应分别测量。见第 1–6 项。

## 14 份可复查的原文

| 序号 | 材料 | 核对内容 |
|---|---|---|
| 1 | [OpenAI 发布说明](https://openai.com/index/meet-skydive/) | 动作执行时仍传入桌面视频，语音以音频 token 输入。12 月 18 日更新 Windows 可用性 |
| 2 | [opendyv 协议记录](https://ottoops.com/opendyv/protocol.html) | 媒体和控制通道分工，客户端研究范围 |
| 3 | [Jarvis Arc 实测记录](https://github.com/TKasperczyk/jarvis-arc/blob/aa401c3f7e03dc167535915535098af1165e81fa/skydive-research/README.md) | 实测命令预览、就绪、精看及语音与动作重叠 |
| 4 | [Jarvis Arc Linux 规格](https://github.com/TKasperczyk/jarvis-arc/blob/aa401c3f7e03dc167535915535098af1165e81fa/skydive-research/LINUX_HARNESS_SPEC.md) | 画面预算、时间映射、光标合成和过期检查 |
| 5 | [Skydive-Research 模型推理](https://github.com/leezhuuuuu/Skydive-Research/blob/3bf7737aed07f5311fb63a82eecd0b18ce322088/docs/02-architecture/model-and-inference.md) | 视觉预算、注入调度推演及云端未知项 |
| 6 | [Skydive-Research 媒体传输](https://github.com/leezhuuuuu/Skydive-Research/blob/3bf7737aed07f5311fb63a82eecd0b18ce322088/docs/02-architecture/media-and-transport.md) | 关于帧内元数据的另一种解释 |
| 7 | [ThinkFlowLab v0.2.0](https://github.com/ThinkFlowLab/openSkydive/releases/tag/v0.2.0) | 12 月 19 日发布，支持任务中途纠正和一次调用安排多步、逐步检查 |
| 8 | [ThinkFlowLab 本地模型说明](https://github.com/ThinkFlowLab/openSkydive/blob/5cae2d7aabf47271520cf8bdcab7a21c5b7fdfbb/docs/local-model.md) | MLX、作用范围、屏幕流、指针遮挡和日常任务限制 |
| 9 | [ThinkFlowLab 实测表与方法](https://github.com/ThinkFlowLab/openSkydive/blob/5cae2d7aabf47271520cf8bdcab7a21c5b7fdfbb/docs/benchmarks.md) | 应用与直接脚本分开计量，叠层开关实验和 Mac 数据 |
| 10 | [ThinkFlowLab 语音纠正修复](https://github.com/ThinkFlowLab/openSkydive/commit/5cae2d7aabf47271520cf8bdcab7a21c5b7fdfbb) | 12 月 21 日提交，处理旧回复取消晚到时新纠正丢失的问题 |
| 11 | [colonelpanic8/freefall v0.14.0](https://github.com/colonelpanic8/freefall/releases/tag/v0.14.0) | 12 月 21 日发布，非官方 Skydive 客户端增加规划速度和 xhigh 选项 |
| 12 | [walidboulanouar/freefall 提交](https://github.com/walidboulanouar/freefall/commit/67d375713405aab12cea4bc5eadab121d822af71) | 12 月 18 日更新后台应用提示。新增十题使用模拟 Mac 和替代模型，只能作工程回归参考。这是另一个同名项目 |
| 13 | [opendyv v0.41.0](https://github.com/OttoOps/opendyv/releases/tag/v0.41.0) | 北京时间 12 月 19 日发布，增加 macOS 和 Windows 窗口跟踪，更新打字时的焦点核对 |
| 14 | [openai-skydive 0.1.2](https://pypi.org/project/openai-skydive/0.1.2/) | 12 月 19 日发布的非官方 Python 客户端，允许自定义视频源和动作空间，不能当作官方公开 API |

## Helljumper 的验证目标

[官方说明](https://openai.com/index/meet-skydive/)已确认操作期间持续输入视频。Helljumper 要在 Mac 上用离线流式模型实现同样的持续观察。0.8B 是本项目选用的模型。评估它在真实输入前后是否保持同一会话，能否及时感知变化并让 Terra 依据新画面继续任务。

[实测报告](continuous-live-2026-12-21.md)已覆盖采集压力、默认队列恢复、指针干扰、三道新题与固定延时复看的对照。0.8B 在角色切换时补到了像素漏检，固定延时也达到了相同完成率。下一轮重点检查无效操作和重复画面能否分开处理。
