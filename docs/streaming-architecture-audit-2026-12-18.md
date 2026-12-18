# 实时桌面链路核对 · 2026-12-18

目标：在 macOS 上通过持续视频理解完成低延迟、可打断的桌面操作。TravelHub 是当前实测界面，测试窗口位于非主屏。OSWorld 官方成绩只作对比参考。

## 公开证据

- Skydive：[官方说明](https://openai.com/index/meet-skydive/)明确写明持续桌面视频在动作执行期间也进入模型，并重建推理栈和电脑控制软件。官方同模型对照的视觉到点击反应速度为 17×/26×，完整 OSWorld 任务约 5×；这不是本项目已达到的指标。具体视觉缓存实现、内部接口、帧率及是否存在独立观察器没有公开，不能擅自补全。
- AnyDive：核对 commit `7591f02fae87ecb2e229f6b5635433d9051e5ffb`。[中文说明第 77–80 行](https://github.com/jd-opensource/AnyDive/blob/7591f02fae87ecb2e229f6b5635433d9051e5ffb/anydive/README_zh.md#L77-L80)明确表示 ScreenCaptureKit 最高 15 FPS 采集，但模型请求接收最新图片，接口不接连续视频。`docs/vision.md`、`app/pilot/transport.js`、`app/pilot/stream.js`确认持久 Responses WebSocket、连接预热、上下文延续、每批最多 16 行动作，以及有限动作的逐行提前执行。点击、文字和拖拽仍等完整校验。不能把它的“streaming action execution”当成模型视觉 KV 缓存的证据。
- Freefall：核对 commit `7b05b12df38fde584642d2765e3b57d56124b8e6`。`app/Sources/FreefallClient/Capture.swift`使用 ScreenCaptureKit，默认最高 4 FPS。`src/freefall/live/agent.py`分别启动画面、音频、模型事件任务；Gemini Live 适配器最高 1 FPS，OpenAI Realtime 适配器发送独立 `input_image`，平时最高 0.5 FPS、动作后短时 2.5 FPS、保留两张图。普通循环和 Live 模式必须区别报告。
- EfficientStream：本项目固定的上游 commit `29736383d1c05a292bd195869e10ec7159b28810`。`video_frames.py`用 PyAV 读取、按时间采样视频帧；`stream_eval.py`通过 `CaptionStream`更新滚动流式状态、按问题时间进行问答，并有历史 KV/字幕/检索路径。上游视频读取器与视频理解模型是不同组件；这不等于一个已具备可靠桌面操作策略的完整产品。

## 本项目的实际瓶颈

当前 `CodexStdio`保留进程，但 `decide()`每次 `thread/start`创建独立临时会话，把当前 PNG、完整规则和上下文交给模型；等待 `turn/completed`之后才返回一个 JSON 动作。`decision.py`还明确要求每轮只输出一个动作。持续运行的本地视频观察没有消掉这条逐步请求的关键路径。

实际 TravelHub macOS 日志（均是 INT4 真实推理；无任务通过声明）：

| 运行 | EfficientStream 更新次数 | 更新中位数 | Terra 单次决策 |
| --- | --- | --- | --- |
| `travelhub-01` | 31 | 189.053 ms | 15,147 ms |
| `travelhub-02` | 261 | 326.068 ms | 4,756–20,266 ms（10 次） |

原始日志位于 `runs/macos-20261218/`。这些时间仅分别衡量观察器更新及决策请求，不能替代端到端响应时间。02 中 AX 文本写入曾被标记 executed，但实际视频没有相应字符，不能把该回执当作输入成功；后续已转向真实键鼠事件并要求视频确认，尚未完成验证。

## 设计含义

1. 捕获流、模型输入流、模型输出流、动作流是四个不同接口。屏幕捕获器是获取真实数据的组成部分，不能以已有流式模型为由省去；也不能把有捕获流或 SSE 就称为模型持续视频理解。
2. Skydive 的公开结果来自整体实时系统优化；不能宣称给普通视觉 API 加 WebSocket 就能复现其速度或视觉状态机制。
3. 本项目要保留 EfficientStream 的持续编码和滚动状态，同时必须消除逐步建立临时决策会话、重复图像请求、等待完整单动作回复的关键路径。它作为观察器是否提高正确率、是否能直接可靠产生动作，都需要真实验证，不能靠架构图判定。
4. 任何动作批次或提前执行都必须保留实际校验和中断；新画面持续进入，过期动作不可继续执行。优化以“画面变化到正确动作”的总延迟为准。
