# Skydive 的屏幕流与动作时序

2026-12-21 核对 · [12 月 17 日的架构对照](skydive-freefall.md) · [本地窗口入口](minicpm-duplex-2026-12-21.md) · [下一轮验证](minicpm-plan.md)

## 公开证据

- **产品披露。** [OpenAI 发布说明](https://openai.com/index/meet-skydive/)说明动作执行期间仍传入桌面画面，语音按音频 token 输入。官方说明不保留屏幕图片、录像或麦克风音频，安全检查标记问题时可能保留转写、屏幕文字摘要和动作记录。[系统卡](https://deploymentsafety.openai.com/gpt-6-1-terra/introducing-skydive)确认使用 GPT‑6.1 Terra。
- **客户端逆向。** [opendyv 协议记录](https://ottoops.com/opendyv/protocol.html)标出 macOS Skydive 26.1213.1002518。研究者记录的 WebRTC 会话通过 H.264 和 Opus 传递屏幕与声音，同时通过有序 DataChannel 传递命令、取消和结果。[开源 Rust 客户端](https://github.com/OttoOps/opendyv)提供了一个独立实现。
- **动作与画面的关联。** [Jarvis Arc 时序分析](https://github.com/TKasperczyk/jarvis-arc/blob/main/skydive-research/LINUX_HARNESS_SPEC.md)描述了命令携带的源画面采集时间、命令 ID、批次顺序和就绪状态。增量预览可以先出现，操作要等完整命令就绪。客户端可拒绝过期或冲突的命令并回传执行结果。协议中的帧遥测字段不能证明每个账号都能收到这些指标。
- **单次环境测量。** [Jarvis Arc 实验报告](https://github.com/TKasperczyk/jarvis-arc/blob/main/skydive-research/README.md)在 1280×720 推流并提交文字的试验中记录约 145 ms 收到输入确认、约 380–700 ms 收到动作批次。另一次语音试验中，首条文字输入命令在说完前约 60 ms 到达。这些结果由第三方报告，本项目没有复测。收到指令、实际点击和页面响应是三个不同的时间点。

## 帧率的证据边界

Jarvis Arc 报告在测试账号上观察到 30 FPS 的采集上限配置。[独立观察汇总](https://www.its-tahir.com/blog/how-openai-skydive-works)提到一台 Mac 上约 30 FPS 的采集，以及另一组感知测试每秒约 3–5 次可区分的画面更新。两组观察的对象和方法不同。现有证据无法确定云端每秒实际编码的帧数或缓存淘汰策略。

## 对 Helljumper 的意义

本地窗口与本地模型可以直接共享内存中的画面，省去网络视频编解码。重点是让采集持续运行，给每条回答标明画面来源，等后续画面证实变化再推进依赖动作。原生 `assist` 的默认流式模式不启用截图复盘，显式传入 `--review-dir` 会写出图片。MiniCPM 的 `duplex --window` 只观察指定窗口，不发出动作。约 8 秒录像处理用时 36–37 秒，[实时窗口复测](continuous-live-2026-12-21.md)已单独记录实测吞吐、触发来源和任务结果。
