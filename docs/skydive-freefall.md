# 谁看屏幕，谁决定下一步

2026-12-17 · Helljumper 的 OSWorld 2.1 路径与 Freefall 源码对照

## 101 的证据（原始 direct 模式）

[官方结果](../benchmarks/osworld/101-stream.json)为 0 分。[逐片记录](../benchmarks/osworld/101-trace.json)来自同一轮模型日志和动作日志。

| 层次 | 观测 | 判断 |
|---|---|---|
| 来宾应用 | 开场和约第 20 秒的两张观察截图均显示 GLB Viewer 正在初始化。约第 65 秒评分过程已切到表格 | 没有证据表明 3D 物体在提交前渲染成功。两张抽样截图不能代表每一帧 |
| 采集与推理 | 1920×1080 桌面采集 73 帧。31 次模型更新各编码两帧，输入 1280×704，共 62 帧，零复用 | 已进入真实视频推理。8 帧因队列积压丢弃，最后 3 帧没有对应的推理结果 |
| 上下文 | 28 次沿用缓存，首次初始化一次，第 39–40 帧和第 69–70 帧因积压重置两次，按页面变化刷新 0 次 | 最后一片刚重置就提交。需要用相同帧序列对比保留和清空缓存才能判断因果 |
| 动作解析 | 16 次空操作写法、12 次动作名大小写不符、2 次其他语法错误 | 解析器全部拒绝。日志不包含参数，不能断言改大小写就能恢复 12 个正确动作 |
| 终止 | 第 70 帧对应的回复为 DONE，18.33 秒结束，未填表 | 模型过早提交。Agent 没有核对用户目标。环境执行提交后由独立评分器判 0 分 |

[agent.py](../benchmarks/osworld/agent.py) 把任务和动作格式交给一个后端，把模型回复直接交给主机。[流式后端](../src/helljumper/streaming/backend.py)在队列满时丢弃积压片段并请求重置。[MLX 引擎](../src/helljumper/models/efficientstream_mlx.py)编码连续帧并更新状态。[host.py](../benchmarks/osworld/host.py)对动作做语法、时间和目标变化检查，执行后调用官方评分器。这轮使用文字任务和单模型直接控制。

## Skydive

[OpenAI 系统卡](https://deploymentsafety.openai.com/gpt-6-1-terra/introducing-skydive)明确指定 GPT‑6.1 Terra。[产品技术说明](https://openai.com/index/meet-skydive/)描述了动作执行时仍在持续输入的桌面画面，以及直接送入模型的音频 token。没有公开独立视频小模型的名称、参数量或分工。[Terra 公开 API](https://developers.openai.com/api/docs/models/gpt-6.1-terra)列出的输入是文字和图像，不能据此还原产品内部的实时接口。

## Freefall

核对 [8fc22dd0 快照](https://github.com/walidboulanouar/freefall/tree/8fc22dd0255aebf05d1aa777dd2920ebdcdd472a)。下文是代码配置和调用方式，用户所选服务可替换默认值。

- [普通模式](https://github.com/walidboulanouar/freefall/blob/8fc22dd0255aebf05d1aa777dd2920ebdcdd472a/src/freefall/brain/loop.py#L2256-L2279)每轮读取最新画面与任务上下文，规划模型逐行生成命令，执行后再看新画面。可用快速模型确认是否完成、是否还要继续。[Python 默认配置](https://github.com/walidboulanouar/freefall/blob/8fc22dd0255aebf05d1aa777dd2920ebdcdd472a/src/freefall/config.py#L187-L200)用 Claude Haiku 5.5 规划、GPT‑6 Luna 判断。语音先走增量转写，配置默认 GPT‑4o mini Transcribe，也能使用本地 Whisper。
- [Mac 客户端](https://github.com/walidboulanouar/freefall/blob/8fc22dd0255aebf05d1aa777dd2920ebdcdd472a/app/Sources/FreefallClient/Capture.swift#L35-L43)以 ScreenCaptureKit 采集，默认最高 4 FPS，按变化与心跳发送 JPEG。[麦克风](https://github.com/walidboulanouar/freefall/blob/8fc22dd0255aebf05d1aa777dd2920ebdcdd472a/app/Sources/FreefallClient/Audio.swift#L44-L55)转为 24 kHz 单声道 PCM16，默认每块 40 ms。
- [Live 模式](https://github.com/walidboulanouar/freefall/blob/8fc22dd0255aebf05d1aa777dd2920ebdcdd472a/src/freefall/live/agent.py#L364-L424)用长连接并行处理音频、画面和工具事件。默认 [gemini-live-1](https://github.com/walidboulanouar/freefall/blob/8fc22dd0255aebf05d1aa777dd2920ebdcdd472a/src/freefall/live/__init__.py#L31)，由实时模型决定下一步。目标名称可以先查 [AX 树，再用定位模型](https://github.com/walidboulanouar/freefall/blob/8fc22dd0255aebf05d1aa777dd2920ebdcdd472a/src/freefall/live/resolve.py#L1-L11)。也能调用检查工具或委派任务。默认定位配置是 Gemini 3.5 Flash Lite。
- [Gemini Live](https://github.com/walidboulanouar/freefall/blob/8fc22dd0255aebf05d1aa777dd2920ebdcdd472a/src/freefall/live/gemini.py#L52-L56)向模型送最多 1 FPS 的画面和 16 kHz 音频。[全双工适配器](https://github.com/walidboulanouar/freefall/blob/8fc22dd0255aebf05d1aa777dd2920ebdcdd472a/src/freefall/live/interactions.py#L1-L24)可选 gemini-live-duplex-1，接收语音时仍能播放回答，通过工具调用执行动作。
- [OpenAI Realtime 适配器](https://github.com/walidboulanouar/freefall/blob/8fc22dd0255aebf05d1aa777dd2920ebdcdd472a/src/freefall/live/openai.py#L47-L61)默认 gpt-realtime-2.1。音频为 24 kHz，画面以图片消息进入上下文，平时上限 0.5 FPS，动作后短时上限 2.5 FPS。可裁剪局部变化，最多保留两张图片。[项目 README](https://github.com/walidboulanouar/freefall/tree/8fc22dd0255aebf05d1aa777dd2920ebdcdd472a#live-mode-preview)将 Live 标为预览，并说明 OpenAI 实时路径当时还未在线验证。

## Helljumper 当前实现

[决策配置与数据流](decision.md) · [052 混合模式实测](../benchmarks/osworld/052-hybrid.json)

本地模型连续观察画面，GPT‑6.1 Terra 按需看最新原图和观察记录。主机检查动作目标，结束前用新画面独立复核。Mac 窗口助手支持本地语音转写和打断。OSWorld 使用文字任务。

要测量观察器的贡献，在相同任务、环境、决策模型和预算下比较 planner 与 hybrid，分别报告任务得分、耗时、调用数、观察事件和丢帧数。direct 保留为本地模型单独行动的对照。
