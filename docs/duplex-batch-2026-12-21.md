# MiniCPM-o 4.5 全双工与 Terra 连续动作对照 · 2026-12-21

**本轮没有减少 Terra 往返。** 允许每次规划两步时，MiniCPM-o 和[上一轮 EfficientStream-0.8B](batch-live-2026-12-21.md)都完成 4/4，各调用 Terra 14 次。两组都没有直接执行同一计划中的第二步。MiniCPM-o 的 15 次动作后检查没有一次取得可用的本地确认。保留原生默认路径。

[测试计划](batch-plan-2026-12-21.md) · [同一题单](../research/batch_tasks.json) · [实验入口](../research/duplex_batch.py) · [事件记录](../benchmarks/integration/duplex-batch-2026-12-21/) · [归档校验](../tests/test_duplex_batch_archive.py)

## 系统 Chrome 实测

使用主屏上的本机 TravelHub 兼容构建，S 为每次最多规划一步，M 为最多两步。每格列出从首个屏幕回调到停止的秒数及实际 Terra 调用次数，不含模型加载。沿用上一轮加强核验的任务、顺序、提示、时间预算和位置保护。四题都已见过，本轮只做回归。窗口保护与现场核对使用 Chrome 界面信息，未向模型提供 AX 或 DOM。

| 目标 | S | M |
|---|---:|---:|
| 餐厅地点 Kyoto | [51.88 / 3](../benchmarks/integration/duplex-batch-2026-12-21/main/01-S.jsonl) | [35.38 / 3](../benchmarks/integration/duplex-batch-2026-12-21/main/02-M.jsonl) |
| 单程且直飞 | [35.92 / 3](../benchmarks/integration/duplex-batch-2026-12-21/main/04-S.jsonl) | [44.84 / 3](../benchmarks/integration/duplex-batch-2026-12-21/main/03-M.jsonl) |
| 访客表单填写 60271948，未提交 | [采集中断 16.40 / 1](../benchmarks/integration/duplex-batch-2026-12-21/main/06-S.jsonl) | [30.67 / 3](../benchmarks/integration/duplex-batch-2026-12-21/main/05-M.jsonl) |
| 筛选 chargebacks 并展开对应主题 | [位置冲突 23.82 / 2](../benchmarks/integration/duplex-batch-2026-12-21/main/07-S.jsonl) | [47.14 / 5](../benchmarks/integration/duplex-batch-2026-12-21/main/08-M.jsonl) |
| 通过独立终态核验 | 2/4 | 4/4 |
| 所有尝试的 Terra 调用 | 9 | 14 |
| 两组均完成的前两题，耗时 / 调用 | 87.80 / 6 | 80.22 / 6 |

M 四题共 158.03 秒，其中等待 Terra 105.94 秒。上轮 0.8B 的 M 组共 147.19 秒，其中等待 Terra 117.36 秒。两轮相隔运行，每题每组一次，远程延迟和本地调度均有波动，不能据此确定稳定速度差。两轮采用相同核验条件，0.8B 的两个问题从同一提交分支，双工模型则在同一会话串行接收两问，第二问能看到第一问的历史。

主测 23 次请求均回报 gpt-6.1-terra。每题复用规划会话，最终验收另起会话。每次请求包含一张从实时流取出的内存关键帧。离线观察和远程规划各自运行。已执行的 15 个动作均有回执，未观察到误输入或提交。唤醒来自 11 次定时器和 4 次画面变化。四份进入执行的两步计划中，三份因缺少本地确认撤回余下步骤，机票还触发目标区域外变化。帮助页 M 另有一次初始坐标越界，整份计划在执行前被拒绝。

### 两次中止与独立复跑

- 表单 S 在点击后采集队列丢弃一张完整画面，第 132 帧记录 `capture_dropped_1`，后续输入被阻止。这是采集端中断。[原配置复跑](../benchmarks/integration/duplex-batch-2026-12-21/repeat3/06-S.jsonl)用时 34.42 秒，Terra 3 次。Guest 保持选中，编号正确，表单未提交。
- 帮助 S 点击后 Terra 两次给出的框分别为 [294,296,459,327] 和 [230,286,495,338]。交集占大框约 37%，低于 60% 的保护阈值，输入被阻止。[原配置复跑](../benchmarks/integration/duplex-batch-2026-12-21/repeat3/07-S.jsonl)用时 52.69 秒，Terra 5 次。页面筛选值为 chargebacks，展开后可见 Handling chargebacks and disputes。
- 两次复跑的队列容量仍为 3，未修改题目、控制器和模型。复跑未重现上述中止，未证明问题已修复，未替换主测失败记录。两次中止都不能单独归因于本地模型。

## 视频与文字输出

[权重清单](../src/helljumper/models/manifest.json)固定 andrevp/MiniCPM-o-4_5-MLX-4bit 的 `2f69d71c5aa81cc5ccc2fd1918b921e611c058db`。加载前校验文件，严格装载 1,101 个张量。[适配器](../src/helljumper/models/minicpm_duplex.py)使用 MLX 4-bit 权重，推理由 PyTorch MPS 执行，语言层量化投影采用 INT4，其他部分用 BF16。沿用 [OpenBMB 全双工接口](https://huggingface.co/openbmb/MiniCPM-o-4_5#duplex-omni-mode)，关闭语音输出并跳过声码器初始化。每题只初始化一次指令，连续调用 streaming_prefill 和 streaming_generate，force_listen_count 为 0。本轮测试视频加文字，未接麦克风。没有保存视频或屏幕图片。

1. ScreenCaptureKit 的目标回调率为每秒 12 次，采样时槽每秒 4 个。实验调度器在推理忙时只保留最新待处理画面，每个视觉单元输入一张。主测 1,100 次采样中，154 次记录了推理结果，931 次在等待队列中被替换，另 15 次在停止时没有对应的结果或替换记录。推理完成时画面年龄中位数 1.82 秒。替换策略和每单元帧数由实验代码选择，不能推断模型只支持某个帧率。
2. 154 次视觉更新里，146 次继续监听，另 8 次延续已作废的文字轮次，没有可用的主动报告。15 次动作后核验的汇总状态均为 timeout，其中两次单列 incomplete，表示首问轮次未结束便终止检查。10 次有第一问返回记录，其中 8 次返回时请求已过期。其余 5 次核验没有记录到文字返回。没有一对完成正反确认。所有文字追问沿用回执后视觉提交，新增图像编码为零。
3. 从对应画面的 callback_ns 到第一问返回，10 次耗时范围 2.79–3.41 秒，中位数 3.02 秒，全部超出 2.5 秒的来源时效。每对问题的 3 秒预算从发起核验起算，起点不同。放宽问题预算无法单独解决画面过期。
4. 10 次首问输出都缺少预期发言标记。一个例子是 [14080,151717,151718,151684]，首个词为 YES。[上游生成代码](https://huggingface.co/openbmb/MiniCPM-o-4_5/blob/fb09628e98b1f55d8d5b863e0eccfcdd11bff499/modeling_minicpmo.py#L3243)收集正文时跳过第零个 token，此例返回的正文为空。实验模式保留原始编号与诊断解码，整轮作废，不把首词补回答案。常规入口仍严格报错。该现象仅限当前权重、适配和提问方式，不能判断模型看错了画面。

## 空框对照

[未聚焦](../benchmarks/integration/duplex-batch-2026-12-21/final-empty/01-S.jsonl)和[已聚焦](../benchmarks/integration/duplex-batch-2026-12-21/final-focus/01-S.jsonl)分别询问三对相反条件，每对最多等 8 秒，不调用 Terra。12 次文字返回中 9 次继续监听，3 次缺少发言标记，可用答案为零。这里 confirmed 只代表测量流程结束。早期诊断目录保留严格检查失败和中间版本的输出，未混入上述数据。主测前另有一次只加载未进入任务的预检。

## 复查与后续

按[上一轮 Chrome 步骤](batch-live-2026-12-21.md)打开对应页面，测量实际窗口与网页区域，使用独立环境与新输出目录。Chrome 驱动实测按步骤拆分，回执页仅转发动作和结果。归档对主测及复跑的 31 个请求标识检查唯一性，并用本地编号代替会话标识。

```sh
PYTHONPATH=src:. .local/duplex/bin/python -m research.duplex_batch \
  --window "$WINDOW_ID" --region "$LEFT" "$TOP" "$WIDTH" "$HEIGHT" \
  --run 02-M --out runs/duplex-recheck/02-M
```

下一轮先用未参与本轮的控件做只读对照，分别记录文字追问与语音提问的完整回答率、第一次有效回答时的画面年龄和错误放行次数。先验证输入协议和时延，再决定是否扩大动作测试。保持现有位置和时效保护。
