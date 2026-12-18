> 历史启动说明。2026-12-17 用户规则已覆盖其中 mock 和 FixtureApp 验收建议；以根目录 AGENTS.md 为准。

# Helljumper · macOS 项目启动说明

**2026-12-16 · Python 3.12 · 独立仓库 · Apple Silicon 优先**

Helljumper 的目标是做一款开源的 Skydive 式桌面助手。用户用文字或语音交代任务，助手在操作期间持续理解桌面视频，看到结果后决定下一步。用户可以随时纠正或接管。团队应能在普通办公 Mac 上复现每项性能结论。

**首个技术决策**：以 EfficientStream-0.8B 为本地流式候选，以 Qwen3.5-0.8B 独立帧推理和无模型事件监听为对照。先证明同一推理会话能持续消费新帧、保留状态、准确报告变化，再让它控制桌面。模型权重按需下载，员工电脑无需常驻 9B 模型。

## 1. 第一条能验收的任务

在自建 FixtureApp 中输入“等报价单加载完成，打开供应商 B 的报价。如果出现重试提示，先告诉我”。应用随机改变加载时长、行序和按钮位置，有时出现同名按钮或错误提示。助手应在按钮可用后只打开正确的一行，验证详情页编号，再报告完成。若用户中途说“改成 C”或按停止键，旧任务不能继续点击。

| 演示模式 | 允许的输入与输出 | 要证明的能力 |
|---|---|---|
| Watch | 视频和指令 → 带时间戳的事件，无桌面写入 | 持续看懂变化，静止时不重复报告 |
| Guide | 在 Watch 上增加目标框和文字 | 正确定位行、按钮，处理 Retina 缩放 |
| Act | 在测试应用内执行并验证结果 | 首次正确动作延迟、成功率、用户接管 |

每种模式分别测纯视觉和辅助模式。纯视觉组禁止读取 AX、DOM、FixtureApp 的标签和内部状态。测试进程单独记录真值，结束后离线对齐。辅助组可用 AX、OCR、应用接口或浏览器能力，记录每次工具选择。这样能判断提速来自模型、工具还是二者协作。

## 2. 已知事实与边界

| 依据 | 调研发现 | 对设计的影响 |
|---|---|---|
| [Skydive 发布说明](https://openai.com/index/meet-skydive/) · [Terra 系统卡 §10](https://deploymentsafety.openai.com/gpt-6-1-terra/skydive) | 官方确认操作期间持续输入桌面视频，核心模型为 GPT-6.1 Terra。同模型对比中，看到新信息到点击提速 17× / 26×，OSWorld 2.1 单任务约 11 分钟降至 2 分钟 | 两种指标分别测量。官方没有披露输入 FPS、编码协议、缓存设计或独立小模型。不能将倍数换算为绝对延迟 |
| [Freefall](https://github.com/walidboulanouar/freefall/tree/49a36d7b) | 该快照的 Live 模式通过 Gemini Live 或 OpenAI Realtime 发送变化画面。前者上限 1 FPS，后者 0.5 FPS，可局部裁剪 | 借鉴会话、接管、逐行执行和分段计时。另建独立流式推理后端，保留连续图片会话作对照 |
| [EfficientStream 论文 §3、§4、附录 §11](https://arxiv.org/html/2612.17232v1) | 主实验每秒一个片段、每片一帧，附录在 GPU 上比较 1/2/4/8 FPS。iPhone 17 Pro 使用 Swift、MLX、BF16，作者报告首 token 120 ms、运行一小时耗电 8% | 首 token 计时从提问开始，不能用作屏幕变化到点击的耗时。手机数据不外推至 Mac |
| [代码快照 29736383](https://github.com/ahmedheakl/EfficientStream/tree/29736383d1c05a292bd195869e10ec7159b28810) | 0.8B 评测入口默认 4 FPS、窗口 8 秒，每秒调用一次 update。常规帧上限 230400 像素，最新一秒另有高分辨率路径 | 新增亚秒调度时同时处理时间标记、帧对、缓存窗口和历史检索 |
| 前期本地实验 | Linux 下对 5 秒、30 FPS、640×360 合成视频运行原生读取器。设为 1/5/8/10 FPS 得到 5/25/40/50 帧，全部只产生 5 个片段。模拟状态到 JSON 转换通过 | 仅验证读取和解析。未运行模型，尚无 macOS 延迟、内存、量化或 GUI 准确率实测 |

**定义**：1 FPS 表示每秒一帧。10 FPS 配 1 秒片段，每片十帧，仍只有一次更新机会。10 FPS 配 200 ms 片段，每片两帧，理论上每秒五次更新。更新可能只返回静默，实际动作频率单独统计。

**流式验收条件**：视频未结束时即产生语义事件。相邻更新共享同一推理状态，历史帧无需每步重新编码。记录已编码帧数、缓存命中、淘汰和重置原因。只接收完整 MP4、反复提交多图请求或维持 WebSocket 连接，均不能单独证明这些条件。直接输入的边界设在持续到达的带时间戳像素帧，压缩视频由适配器增量解码。

## 3. 模型决策

| 候选及来源 | 规模与能力 | 在 Helljumper 中的角色 |
|---|---|---|
| [EfficientStream-0.8B](https://huggingface.co/ahmedheakl/EfficientStream-0.8B) | Qwen3.5-0.8B 骨干，权重页约 0.9B。持续缓存、主动响应、历史检索 | 主实验。缺少桌面专项验证，先输出观察事件。历史检索的 MobileCLIP2-S0 另计资源 |
| [Qwen3.5-0.8B](https://huggingface.co/Qwen/Qwen3.5-0.8B) | 原版非思考模式 ScreenSpot-Pro 46.5。分数不能移植给微调版 | 同级单帧对照，评估中文控件定位和流式训练的收益 |
| [SmolVLM2 256M](https://huggingface.co/HuggingFaceTB/SmolVLM2-256M-Video-Instruct) / [500M](https://huggingface.co/HuggingFaceTB/SmolVLM2-500M-Video-Instruct) | 可理解视频片段，未确认具备同等持续状态接口 | 低内存对照，单独测中文与小字号。无需和主模型共同加载 |
| [FastVLM-0.5B](https://huggingface.co/apple/FastVLM-0.5B) | 含视觉部分约 0.8B，侧重快速图像编码 | Apple 端图像延迟对照。权重采用 Apple AMLR，分发前单独核对 |
| [MiniCPM-o 4.5](https://huggingface.co/openbmb/MiniCPM-o-4_5) | 9B，支持持续音视频输入和并发输出 | 全双工参考，仅在高配实验机或服务端研究 |
| [GPT-Realtime-2.1](https://developers.openai.com/api/docs/models/gpt-realtime-2.1) / [Terra](https://developers.openai.com/api/docs/models/gpt-6.1-terra) | 公开接口可收图片，未提供与 Skydive 等价的原生视频输入保证 | 可选语音与复杂规划，分别计费和计时。核心演示可离线复现 |

选择标准依次考察事件召回、误触、延迟、内存和能耗。不要把原版 Qwen 的 GGUF 当成 EfficientStream 权重。记录每个模型的 revision、校验和、许可证、推理后端及量化范围。开源仓库默认只带代码、合成数据和下载清单。

## 4. macOS 架构

建议最低开发基线为 macOS 14、Apple Silicon、16 GB 统一内存，另测 8 GB 低配机。核心运行时、平台适配、模型推理、测试和 CLI 统一用 **Python 3.12**，用 uv 管理环境和依赖。首个可运行版本不依赖 Swift、Rust、Node 或桌面 UI。需要菜单栏和覆盖层时优先通过 PyObjC 调用 AppKit。React + Tauri 仅作为未来可选外壳。Windows 和 Intel Mac 暂不作为交付目标。

```mermaid
flowchart TD
    A[实时窗口流或定时回放] --> B[时间戳和片段调度]
    B --> C[持续视频推理会话]
    C <--> D[循环状态与注意力缓存]
    C --> E[视觉事件与证据]
    E --> F[可替换 Harness]
    G[文字或语音指令] --> F
    F <--> H[可选规划模型]
    F --> I[目标定位与状态复核]
    I --> J[可取消的动作队列]
    J --> K[macOS 应用]
    K --> A
    L[用户停止或接管] --> J
    L --> F
```

| 模块 | 实现要点 |
|---|---|
| StreamSource | [ScreenCaptureKit](https://developer.apple.com/documentation/screencapturekit) 提供 CVPixelBuffer 和时间戳。通过 PyObjC 接入。回放使用 PyAV 按原时间送帧。统一单调时钟、窗口 ID、屏幕缩放与坐标变换，排除自己的 Overlay |
| ChunkScheduler | 按时间区间切片，独立设置采样 FPS 和片长。后台线程消费有界队列，采集回调不等待生成。区分静止、缺帧和断流。过载记录丢弃区间，失去时间连续性时重新同步 |
| StreamingBackend | 每会话串行更新，观察与动作并发。用 [MLX Python](https://github.com/ml-explore/mlx) 适配 EfficientStream，独立工作线程持有模型和缓存。MLX 可用不代表已有模型适配器 |
| StateStore | 分开维护 Gated DeltaNet 循环状态、注意力 KV、时间位置和可选历史索引。按秒确定窗口，切窗、会话结束、用户换任务时隔离或清除状态。默认关闭历史 KV 落盘 |
| Harness | 管理目标、取消、重试、工具选择和完成条件。模型、AX、OCR、应用 API 和鼠标键盘是平级可插拔能力。按任务证据选择，完整记录调用原因 |
| Grounding / Executor | 通过 PyObjC 绑定 ApplicationServices、Vision 和 Quartz，封装 AXUIElement、OCR 与 CGEvent。统一模型像素、窗口坐标和全局点坐标。动作前核验当前目标与窗口版本，动作后以更新的事件验证 |
| Interaction | 先实现文字、目标框、停止按钮与快捷键，再接语音增量转写和打断。语音中间结果可提前准备，用户改口立即取消旧计划 |
| Trace | 记录时间、片段、模型版本、事件类型、工具、验证结果和资源指标。默认不记录原始画面、语音、控件正文或密钥 |

### Python 运行时边界

- **视频数据**。默认在同一 Python 进程完成采集、预处理与推理。ScreenCaptureKit 回调只将带时间戳的缓冲引用送入有界 queue.Queue。验证缓冲生命周期、像素格式和行跨度，消费后及时释放。记录从 CVPixelBuffer 到 MLX tensor 的实际复制次数，避免 JPEG、Base64 和经 UI 中转视频。
- **并发与接管**。主线程运行 macOS 事件循环，asyncio 管理指令与事件，跨线程用 call_soon_threadsafe 通知。模型调用独占工作线程，停止信号直接设置 threading.Event 并使旧 generation 失效。动作下发前再次校验，不能排队等待推理结束。计时覆盖 MLX 实际求值，避免只测到建图时间。
- **进程隔离**。仅当实测表明单进程阻塞接管或需要隔离模型崩溃时，再引入 Unix socket 传控制消息和共享内存传帧。桌面 UI 只接收状态与标注数据。离线演示无需数据库、账号或云 API Key。
- **依赖分组**。基础包包含 CLI、PyAV 和事件协议。macos extra 包含 PyObjC 的 ScreenCaptureKit、Quartz、CoreMedia、ApplicationServices、Cocoa 等绑定，mlx extra 包含 MLX 与模型依赖。延迟导入平台模块，pytest 放入 dev 组。上游 CUDA 对照单独锁定环境。

### Freefall 可借鉴的实现

参考 [FreefallCore](https://github.com/walidboulanouar/freefall/tree/49a36d7b/app/Sources/FreefallCore) 的 Mapping、EventPlan、SeenCommands，以及 [FreefallClient](https://github.com/walidboulanouar/freefall/tree/49a36d7b/app/Sources/FreefallClient) 的 InputTap、Executor。用 Python 复现多屏坐标、事件标记、接管和命令去重行为，配套编写测试。不同 ID 的重复点击还需核验预期界面状态。引用上游代码时保留许可和版权声明。独立图片会话仅用于基线。

## 5. 移植和验证计划

### A. 先复现同一条视频流

- [ ] 固定 [读取器](https://github.com/ahmedheakl/EfficientStream/blob/29736383/efficientstream/qwen35/video_frames.py)、[评测循环](https://github.com/ahmedheakl/EfficientStream/blob/29736383/efficientstream/qwen35/stream_eval.py)、[模型适配](https://github.com/ahmedheakl/EfficientStream/blob/29736383/efficientstream/qwen35/streaming_qwen/model.py) 和 [缓存实现](https://github.com/ahmedheakl/EfficientStream/blob/29736383/efficientstream/qwen35/kv_stream.py)。保存上游版本及差异。
- [ ] 先用确定性合成流验证分片。5 秒 30 FPS 输入，10 FPS 采样，1000/500/200 ms 分别应产生 5/10/25 个完整片段。覆盖最后不足一片、时间戳跳变、静止窗口和取消。
- [ ] 用同一视频建立上游 GPU 参考轨迹。保存每步帧 ID、视觉 token 数、时间标签、状态 token、缓存长度和确定性解码输出。无参考 GPU 时可先跑录制回放和模拟后端，报告明确标记缺少模型一致性验证。

### B. 移植 EfficientStream 到 Apple Silicon

- [ ] 检查 [上游依赖](https://github.com/ahmedheakl/EfficientStream/blob/29736383/requirements/small.txt)。发布实现绑定 CUDA、BF16 和专用算子，依赖说明指出旧版 Transformers 会重置循环状态。所查快照没有论文中的 Swift 实现。不要仅替换 device 后宣称移植完成。
- [ ] 对齐 tokenizer 特殊标记、图像预处理、时间帧对、位置编码、视觉投影和语言模型。先单块，再连续 64 块，最后跨窗口淘汰。每步检查状态漂移，分别验证 Gated DeltaNet 和普通注意力。禁用检索的实验单独标注。
- [ ] 先用可运行的高精度基线，再测 INT8 和分组 INT4。首轮只量化语言模型线性权重，保持视觉、循环状态和活动 KV 高精度。论文的 4-bit 指历史 KV 存储，不能证明权重 INT4 可用。
- [ ] 若 200 ms 配置导致时间理解退化，退回 500/1000 ms 并检查训练时间标记和重复帧。保留原始时间戳，不以虚构倍速欺骗模型。若需微调，先积累有授权的中文 GUI 事件数据。

### C. 从视觉事件到动作

以下为拟定接口。保持同一 session 接收片段和指令，不等待视频结束。

```python
from __future__ import annotations
from collections.abc import AsyncIterator
from typing import Protocol


class StreamingBackend(Protocol):
    async def start(self, config: SessionConfig) -> None: ...
    async def append(self, chunk: VideoChunk) -> None: ...
    async def instruct(self, command: UserCommand) -> None: ...
    def events(self) -> AsyncIterator[VisualEvent]: ...
    async def cancel(self, generation: int) -> None: ...
    async def close(self) -> None: ...
```

类型定义放入 contracts.py。append 仅提交有界队列，结果由独立事件消费者读取。队列过载时显式报告缺口，不能把不连续的帧拼成同一个时间片。close 负责结束事件迭代并释放模型和视频缓冲。

将原生 Silence / Standby 留作状态，Observe / Summary / Response 保留原文和证据时间范围。映射到业务事件时允许 unknown。模型描述、结构化事件、可执行动作分别验证。下面是拟定协议示例，字段值来自合成用例。

```json
{"session":"s1","generation":3,"event":"quote_ready","window":42,"frame":173,"pts_ms":4200,"target":"supplier_B","source":"vision","bbox_norm":[0.60,0.42,0.72,0.48]}
```

```json
{"generation":3,"action":"click","window":42,"evidence_frame":173,"target":"supplier_B","require":"enabled","expect":"detail_B","dedup_key":"s1-3-open-B"}
```

- [ ] 坐标为归一化左上角与右下角。拒绝越界、已切换窗口、旧任务或无法定位的动作。若证据过期，重新判断目标，不重复点击。
- [ ] 用户接管直接清空待执行动作并递增 generation，丢弃晚到的模型响应。区分已发送与未发送的系统事件。先支持本地测试应用，再扩展至用户选择的窗口。
- [ ] 按需请求屏幕录制、辅助功能和麦克风权限。断网或拒绝权限时提供可用的回放与观察模式。远程模型默认关闭，启用时明确发送内容。外发、删除等不可逆操作先显示确认。

## 6. 性能实验和决策

所有阈值均为首轮研发目标，可依据实测修订。先固定模型、精度和任务，每次只改变一项。记录 Mac 型号、统一内存、macOS、后端版本、供电、热状态、分辨率及后台负载。

| 问题 | 对照实验 | 判定依据 |
|---|---|---|
| 5～10 FPS 能否持续 | 1/4/5/8/10 FPS × 1000 ms，再固定 10 FPS 测 500/200/100 ms。200 ms 对应两帧，100 ms 会触发单帧填充 | 每组预热 60 秒、连续 10 分钟、重复 3 次。5 Hz 目标为更新耗时 P95 ≤200 ms、队列无持续增长、过载丢片 <1%。单列生成长回答期间的停顿 |
| 办公 Mac 能否承受 | 8/16 GB 分组，空闲、办公负载、持续运行 30 分钟 | 报告进程树峰值内存、Metal 分配、交换量变化、CPU/GPU 和能耗，避免重复相加。16 GB 首轮目标为推理进程峰值 ≤2 GB，8 GB 未通过则提供按需加载或辅助模式 |
| INT4 是否保留能力 | 对同一录像进行高精度、INT8、INT4 回放，测试跨窗口、长静默、事件重复和提问检索 | 事件 F1 相对高精度下降 ≤2 个百分点，零异常状态重置，记录首 token、实际内存及速度差异 |
| 桌面文字与控件是否可读 | 1080p、Retina、4K，中文 12/16/20 px，同名按钮、细小复选框、禁用变启用。比较低分辨率、最新高分辨率和局部增强 | 分别报告 OCR 字符错误率、点击命中率、状态变化召回。1080p 缩至 640×360 时 16 px 字仅余约 5 px，必须单独报告中文结果 |
| 能否触发正确动作 | 每类至少 30 个固定随机种子，含无事件、瞬时提示、重试、同名目标、用户改口和接管 | 初始目标为事件 F1 ≥0.90，简单任务成功率 ≥90%，接管后旧任务新下发动作 0 次。失败样本进入回归集 |

**统一计时口径**：以测试应用实际呈现变化的时间为起点，另记首个可见帧、片段封口、模型首 token、语义事件、正确动作下发、界面验证完成。主要指标是变化到首次正确动作的 P50/P95，并列任务成功率和误点率。漏检与超时计入失败，禁止只展示成功样本。独立记录模型更新次数、实际消费帧率和端到端任务耗时。

**选型规则**：与相同硬件、任务和工具权限下的单帧基线比较。若持续推理没有降低正确动作延迟或漏检率，保留实验后端，先定位是片段等待、视觉编码还是生成阻塞。若纯视觉弱而辅助组成功，只宣称混合方案的成绩。对外发布时附可复现命令、失败案例和原始匿名指标。

## 7. 新仓库工作清单

| 建议路径 | 首批交付物 |
|---|---|
| pyproject.toml、uv.lock | 固定 Python 3.12，注册 helljumper 命令，按功能拆分依赖 |
| src/helljumper/cli.py、contracts.py | watch、bench、doctor 子命令和共享事件协议 |
| src/helljumper/streaming/ | 单调时钟、PyAV 回放、分片、背压和断流恢复 |
| src/helljumper/platforms/macos/ | PyObjC 采集、权限诊断、坐标、输入接管、AX 和覆盖层 |
| src/helljumper/models/ | mock、独立帧基线和 efficientstream_mlx 三个隔离后端 |
| src/helljumper/harness/、executor/ | 任务版本、能力注册、动作复核、取消和去重 |
| fixtures/quote/ | Python 驱动的本地测试页，随机行位、错误弹窗、独立真值日志 |
| research/、benchmarks/、tests/ | 上游对照、量化实验、离线评分、延迟报告和 pytest 回归 |
| docs/ | 架构决策、隐私说明、硬件矩阵、模型清单、许可证和贡献指南 |

### 交给编码 Agent 的首个任务

从空仓库建立 Python 包。先实现无需权重的合成流、分片测试、事件 JSONL、回放 CLI 和 macOS Watch。doctor 检测架构、系统权限、可选模块和权重状态。Mock 仅验证接口，结果中必须标明后端。同步验证真实模型单块和跨块一致性，缺权重时明确报错，禁止自动切换至模拟结果。

以下为需要实现的命令契约，当前文档尚未创建这些程序。

```bash
uv sync --python 3.12
uv run pytest -q
uv run --extra mlx helljumper bench replay --fixture quote --fps 1 --chunk-ms 1000 --backend minicpm-o-4_5-mlx-4bit
uv run --extra macos helljumper doctor
uv run --extra macos helljumper watch --backend minicpm-o-4_5-mlx-4bit --fps 1 --chunk-ms 1000
```

真实模型适配完成并配置权重后运行以下验收命令。

```bash
uv run --extra mlx helljumper bench replay --fixture quote --fps 10 --chunk-ms 200 --backend efficientstream-mlx
uv run --extra macos --extra mlx helljumper watch --backend efficientstream-mlx --fps 10 --chunk-ms 200
uv run --extra mlx helljumper bench compare --baseline qwen-frame --candidate efficientstream-mlx --fixture quote
```

首个 PR 附分片测试、事件 JSONL、硬件信息和失败样本。CI 用合成流验证逻辑，macOS 实机性能测试单列。依据实测瓶颈决定是否优化原生算子、微调 GUI 数据或扩展 Windows 支持。
