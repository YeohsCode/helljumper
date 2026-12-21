# 单步与连续动作实测 · 2026-12-21

**暂不将批量执行设为默认。** 加强核验后，系统 Chrome 两组均完成 4/4，均调用 Terra 14 次。允许两步规划的组共用 147.19 秒，单步组 132.57 秒。两步组四次待执行的第二步都退回了 Terra。此轮没有节省请求，也没有观察到提速。

[计划与判分规则](batch-plan-2026-12-21.md) · [题单](../research/batch_tasks.json) · [脱敏事件](../benchmarks/integration/batch-live-2026-12-21/) · [归档校验](../tests/test_visual_batch.py)

## 执行结果

S 每份计划最多一步，M 最多两步。每格为首个窗口回调到终止的秒数和实际 Terra 调用次数，不含模型加载。每组每题跑一次主测、一次追加复验。单次速度受远程等待和本地转发影响。

| 任务 | 主测 S | 主测 M | 加强核验 S | 加强核验 M |
|---|---:|---:|---:|---:|
| 餐厅地点 Kyoto | [31.48 / 3](../benchmarks/integration/batch-live-2026-12-21/main/01-S.jsonl) | [30.68 / 2](../benchmarks/integration/batch-live-2026-12-21/main/02-M.jsonl) | [32.87 / 3](../benchmarks/integration/batch-live-2026-12-21/guarded/01-S.jsonl) | [42.43 / 3](../benchmarks/integration/batch-live-2026-12-21/guarded/02-M.jsonl) |
| 单程且直飞 | [27.78 / 3](../benchmarks/integration/batch-live-2026-12-21/main/04-S.jsonl) | [31.95 / 3](../benchmarks/integration/batch-live-2026-12-21/main/03-M.jsonl) | [27.61 / 3](../benchmarks/integration/batch-live-2026-12-21/guarded/04-S.jsonl) | [30.46 / 3](../benchmarks/integration/batch-live-2026-12-21/guarded/03-M.jsonl) |
| 访客表单填入测试编号 | [25.04 / 3](../benchmarks/integration/batch-live-2026-12-21/main/06-S.jsonl) | [33.04 / 2](../benchmarks/integration/batch-live-2026-12-21/main/05-M.jsonl) | [30.20 / 3](../benchmarks/integration/batch-live-2026-12-21/guarded/06-S.jsonl) | [27.48 / 3](../benchmarks/integration/batch-live-2026-12-21/guarded/05-M.jsonl) |
| 帮助主题筛选和展开，旧题 | [拦截 10.94 / 1](../benchmarks/integration/batch-live-2026-12-21/main/07-S.jsonl) | [拦截 8.80 / 1](../benchmarks/integration/batch-live-2026-12-21/main/08-M.jsonl) | [41.89 / 5](../benchmarks/integration/batch-live-2026-12-21/guarded/07-S.jsonl) | [46.81 / 5](../benchmarks/integration/batch-live-2026-12-21/guarded/08-M.jsonl) |
| 页面达到目标并通过独立核验 | 3/4 | 3/4 | 4/4 | 4/4 |
| 所有尝试的请求数 | 10 | 8 | 14 | 14 |
| 仅双方成功任务的请求数 | 9 | 7 | 14 | 14 |
| 仅双方成功任务的总耗时 | 84.30 | 95.67 | 132.57 | 147.19 |
| 其中等待 Terra，含服务与传输 | 67.21 | 77.94 | 101.44 | 117.36 |

独立检查了 Chrome 控件。餐厅框值为 Kyoto，机票页单程、直飞均已选中且保持经济舱，争议表单为 Guest 和 60271948。复验中帮助页筛选值为 chargebacks，只余 Payments & Invoicing 主题，显示 Handling chargebacks and disputes，未打开文章。主测两次拦截时页面均未输入。合计 30 次有回执的操作，没有观察到错误输入、提交或假完成。其他未操作字段未做逐像素一致性检查。

### 首轮发现

- 主测 M 餐厅与表单由一份计划产生两个动作。点击后读取已提交视频状态，检查变化位置，再输入。两题各节省一次调用。机票组第一步后目标区域外有变化，丢弃后续点击，重新读取当前画面再规划。主测两组的帮助页点击纵坐标均为 192，目标框从 286 开始，拒绝整份计划。
- 主测中 12 次本地正向检查全部为肯定。另在[已聚焦空框](../benchmarks/integration/batch-live-2026-12-21/probe/focus.jsonl)和[未聚焦空框](../benchmarks/integration/batch-live-2026-12-21/probe/empty.jsonl)进行[反向检查](../research/batch_probe.py)。每种状态三个问题对，分别问聚焦与未聚焦、显示 Kyoto 与为空、为空与显示 Osaka。每对问题分支自同一提交。12 个回答全是 Yes，其中包括与现场冲突的答案。两次诊断均未调用 Terra。这个结果针对当前模型、提示和画面配置，无法外推到其他用法。

### 修正与复验

每次同时询问预期和相反条件。只有同一提交上的完整 YES、NO 且来源有效、目标区域检查通过，才允许继续同一批次。否则撤销后续步骤。重新规划使用最新画面和已发布动作记录。点击坐标与目标框矛盾时，允许每题一次重新规划，未提供修正坐标。

- 复验 18 对查询都来自同一对内的相同提交，额外视觉编码均为零。13 对为双肯定，5 对为 YES、NO。后者也不能证明模型普遍能判断输入状态。M 组的三个文字输入都在聚焦后因双肯定撤回，机票组因目标外变化撤回。独立终态核验全部由 Terra 执行。
- 两组帮助页都再次触发坐标冲突。拒绝后，Terra 在最新画面上重新生成有效点击，双方均完成。每组额外请求一次。两项改动同时进入复验，未据此单独估计各自的耗时影响。
- 加强核验后 M 总耗时比 S 多 14.62 秒，等待 Terra 多 15.92 秒。此样本中的时间差主要来自远程等待。两组的 token 统计分别为 115,337 和 114,838，包含重复上下文，不代表账单。每题各一次，不能推断稳定的速度差。

### 中断

[第一次尝试](../benchmarks/integration/batch-live-2026-12-21/stop/02-M.jsonl)因点击点在框外而未进入执行。[第二次尝试](../benchmarks/integration/batch-live-2026-12-21/stop2/02-M.jsonl)的计划包含聚焦和打字。第一次点击已实际聚焦，发送回执之前按下回执页的 Stop，收到 cancelled，程序以 InterruptedError 结束，没有发出第二步。复查框仍为空。测试覆盖显式中止，未验证物理键鼠自动接管、语音改口或撤回已发出的操作。

## 实现与复查

- [规划协议和位置检查](../src/helljumper/harness/visual_batch.py) · [实验入口](../research/live_batch.py) · [实时采集、模型和中断](../research/live_pair.py)。主屏系统 Chrome，使用本机 TravelHub 兼容构建。ScreenCaptureKit 窗口区域为 (1,88,2543,1228)，上限每秒 12 个回调，每秒 4 个采样时槽，500 毫秒一块。离线 [EfficientStream-0.8B 权重](../src/helljumper/models/manifest.json)用紧凑配置。复验 S、M 各处理 520、580 个采样，调度器跳过均为 0。没有保存屏幕图片或录像。
- [Chrome 驱动](../research/live_chrome.js)通过本机回执页分步执行，检查页面、动作编号、时效和允许文字。AX 仅用于环境保护和独立评分，未送入规划器。实测在 CUA 内按动作拆分调用。仓库驱动在测试后同步了实际使用的原文比对，并补充中断提示，日志保留运行时脚本摘要。
- 规划和终态核验仍由 Terra 读取内存关键帧。每题复用规划会话，终态核验另起会话。主测 18 次、复验 28 次、取消尝试 2 次，均回报 gpt-6.1-terra。归档检查了 48 个请求标识无重复，将会话标识替换为本地编号。原生 assist 未切换默认策略。首轮和复验代码摘要不同，当前版本包含复验保护。
- 用当前版本复查时，先打开对应任务的初始页面，测量实际窗口与网页区域，再运行下方命令。在本机回执页启动对应的 Chrome 驱动，传入题目路径、允许文字和相同区域。每次使用新输出目录。需要真实模型权重和可用的 Terra stdio 会话。

```sh
PYTHONPATH=src:. .local/all/bin/python -m research.live_batch \
  --window "$WINDOW_ID" --region "$LEFT" "$TOP" "$WIDTH" "$HEIGHT" \
  --run 02-M --out runs/recheck/02-M
```

## 下一步

先在不同控件上独立验证已聚焦、未聚焦、光标闪烁和错误字段。对照不含候选答案的状态读取与正反检查，记录错误放行和拒绝率。保留 Terra 重判和独立验收，在新任务上比较实际完成率、误操作和整题耗时。暂不放宽位置保护。
