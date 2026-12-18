# 视频状态接口与持续规划 · 2026-12-18

> 后续用户已授权第三步实际执行。[第三步真实结果](travelhub-step3-2026-12-18.md)发现了定位失败和错误完成声明；后续已加入输入回执约束，并改为用中性缓存事实进行文字条件核对。本文保留前一阶段的实际执行记录，不代表当前闭环通过。

用户授权范围为完成前两步，并推进到第三步开始。当前已在副屏 TravelHub 接入真实视频、读出流式缓存并生成首个纯文字短计划；已按范围在首个输入动作前停止。没有完成搜索、点击或任务验收。

## 实现

- `Backend.query(question, minimum_frame, timeout)` 只在真实推理工作线程上查询已提交缓存。返回 generation、源帧、PTS、commit、page、完成原因和额外视觉编码次数。查询超时会通知实际解码取消；更换任务代次会使旧查询失效。
- `VideoState` 提供查询、条件等待和命名目标定位。回答过期、与新画面不一致、解码不完整或坐标格式错误时明确不可用。位置必须来自模型，未接 AX 控件树、OCR 或截图模型兜底。像素检查用于拒绝已移动的目标，不产生模型语义。
- `CodexStdio.complete()` 新增任务级持久会话。`plan_state()` 只有文字状态参数，没有 PNG 参数；每轮最多 4 个条件步骤。步骤包含命名目标与可见后置条件，避免让规划器猜坐标。新任务建立新会话；旧截图诊断路径仍保持独立。
- macOS `assist` 默认使用 `stream` 模式。视频继续进入 EfficientStream；Terra 只接收状态文字和操作回执。无调试截图记录时，连续帧也不再逐张转换 PNG。新模式仅接真实 Quartz 键鼠事件，输入回执与视频确认分别记录。
- `--start-only` 完成真实采集、缓存读取和首个真实计划后发出 `step3_started`，停止前不发送输入。`hybrid` 与 `planner` 为显式选择的旧截图诊断路径。新模式当前要求 Codex stdio，没有到其他接口的静默替换。

## 实际验证与未通过项

使用固定 EfficientStream checkpoint `a21fc245c09b9f65e466e5d7b9c08e86eb57f6e1`，显式语言线性层 INT4。模型身份、依赖和源码摘要保存在原报告的 provenance 内。

1. `runs/macos-20261218/video-state-integration-01/`：图像预算 518400；首次缓存查询读出 `Where are you going?`，额外视觉编码 0，但画面在变化，结果标为不可用。随后实际 pressure level 2 中断推理，未运行规划验证。失败报告保留。
2. `runs/macos-20261218/video-state-integration-02/`：图像预算显式改为 230400，在副屏新的 TravelHub 首页读取真实连续视频。缓存回答正确区分占位文字，未发现弹窗时回答 `None`，并对当前可见 TravelHub 品牌名条件回答 `YES`；额外视觉编码均为 0。
3. 同轮两次真实 Terra 调用的 thread_id 相同，session_turn 分别为 1、2，image_inputs 均为 0。第二轮服务报告 cachedInputTokens=3127。耗时分别 2450.016 ms 与 1638.308 ms。这是一组只读、较小上下文的请求，不能据此声称整体提速比例。
4. **定位未通过**：EfficientStream 返回不完整的坐标 JSON，并复述了提示里的示例字段，接口拒绝；未执行点击。后续提示已移除示例坐标和示例可见标签，修改后的定位尚未复验。格式检查通过也不能证明坐标正确。
5. `runs/macos-20261218/travelhub-step3-start-01.jsonl`：新 `assist --mode stream --start-only` 真正接通 TravelHub 视频和缓存。真实 Terra 产生“点击 Where are you going? 输入框 → 输入 Paris”的两步条件计划，首轮耗时 2549.462 ms，image_inputs=0。随后记录 `step3_started,input_posted=false` 并退出，stderr 为空。

原始成功只读报告的副本见 `benchmarks/integration/video-state-live-2026-12-18.json`；只证明报告所列调用实际发生，不是桌面任务通过。真实窗口位置为 x=-1900、y=750，尺寸 1280×900；未打开主屏测试窗口。

## 复现

选择已在副屏打开的实际 TravelHub 窗口，用新的输出目录保留每轮证据：

```bash
PYTHONPATH=src:. .venv/bin/python research/check_video_state.py \
  --window WINDOW_ID --max-pixels 230400 --out runs/video-state-new

.venv/bin/helljumper assist --window WINDOW_ID --mode stream --background \
  --bits 4 --max-pixels 230400 --record-model-text --start-only \
  --instruction '找到目的地框，输入 Paris，确认输入，等待并选中 Paris 建议项。'
```

当前继续第三步前，首先要解决并验证命名目标定位，再验证真实键鼠输入和后续视频确认。取消 `--start-only` 并不表示这些能力已经通过。
