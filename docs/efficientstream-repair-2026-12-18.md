# EfficientStream 修复与 OSWorld 验证 · 2026-12-18

当前默认观察器改为 EfficientStream-0.8B，原始 checkpoint revision 为 `a21fc245c09b9f65e466e5d7b9c08e86eb57f6e1`，文件清单与校验值见 `src/helljumper/models/manifest.json`。默认 BF16；本轮成功执行的诊断显式采用语言线性层 INT4。没有自动切换模型、精度或模拟输出。

**结论：缓存机制已有真实模型的局部验证；通用语义、动态目标执行和官方 OSWorld 端到端任务尚未通过。** 下文分别记录实际执行、失败和未验证项。

## 实现修复

1. EfficientStream 改用 `text_anchor_pair_compare_commit_v3`。文本指令与第一屏分离，所有视觉轮次都可淘汰。变化比较只读取文本锚点、前一片与新一片的已编码特征，不含旧描述。模型确认后同时恢复 attention 与 recurrent 文本状态，再提交新页面。只生成一次提交页观察，避免候选观察、比较、提交观察三次解码。比较不能给出 YES/NO 时明确失败。
2. 取消信号传入缓存追问和比较解码。模型异常立即通知事件消费者并上抛，不能在观察器已经失败时继续把运行记成正常 hybrid。真实并发取消和故障恢复的集成验收尚未完成。
3. 采集端像素变化不再抹掉全部时间证据。模型确认切页或动作后仍淘汰旧页文字；其他画面变化将不一致的观察从 `observations` 降为 `historical_observations`，附带真实源帧、时间和 scope。决策模型明确被告知历史文字不能证明当前目标、坐标或完成。缺少当前文字也记录 `observer_status`，不能隐瞒观察缺失。动画期间是否提高任务成功率尚未实测。
4. 记录截图请求开始/完成、决策请求/回复、动作提议接收及 `env.step` 开始/返回的 monotonic 时间。截图 PTS 改为收到画面的时间，避免慢截图请求的开始时刻被误当作画面时刻。未测得来宾实际处理输入的时间，日志字段明确为 null；没有把控制器往返等同于输入延迟。
5. 每次运行记录源码 SHA-256、Git commit 与 dirty 状态、依赖版本、checkpoint 清单。OSWorld host 记录任务和 evaluator 文件摘要。`--record-model-text` 显式保存真实模型文字、比较原文和比较 token IDs。默认继续脱敏。
6. 内存检查改用实际 `memory_pressure -Q` 的系统可用内存估计，同时保留独立内存压力门槛、1 GiB 余量、5% 容量底线和加载预算。移除了只检查 pressure 的环境变量捷径。真实 pressure level 2 仍会停止推理。
7. 默认缓存追问优先读取输入框、展开菜单和弹窗，缺少这些控件才读页面标题。原追问在 Paris 输入存在时仍只返回大标题；[真实异步复验](../benchmarks/integration/osworld-052-queue-field-probe-int4.json)在同一实际截图上返回 `The input field contains the value "Paris".`。

视觉编码、比较和提交分别记录耗时。先实际执行 `mx.eval(feats)` 再开始比较计时，避免 MLX 延迟执行使视觉编码耗时被错误归入比较解码。这里没有据此声称任务提速。

加入上述计时边界后的[最后一次复验](../benchmarks/integration/osworld-052-observer-int4-final.json)在模型输出前再次触发真实 pressure level 2；因此成功诊断只代表其报告所绑定的源码，最新计时路径没有取得新的推理结果。当前机器的持续可运行性没有通过验收。

动作前的目标检查继续保留，没有通过放宽阈值制造成功。移动弹窗跟踪、来宾输入耗时瓶颈、MiniCPM 的完整复验均未声称完成。

## 基于 OSWorld 052 的真实观察诊断

052 task 文件通过 Codex 内置浏览器读取，按官方 manifest 实际 SHA-256 校验通过。浏览器可读取该文件，本地 Hugging Face CLI 的任务库和素材库 auth_check 仍返回 401；二者是不同能力。素材库树可见，不据此声称素材文件已下载。

站点采用官方 OSWorld-web `60c89fe6a8ed934668619d8d26132848239eb8ee` 指定的 TravelHub 子模块 `9b664c60c040d4d5f709367a616bf21b2f0765ff`，没有修改站点代码或关闭其 anti-devtools 行为。内置浏览器通过可见输入框键入 Paris，获取[首页与 Paris 下拉框实际截图](../benchmarks/osworld/captures/052-native/input.json)。页面有时自行跳转至 Google；只将工具已实际核对为 TravelHub 的两张图纳入诊断。截图经本地表单原样落盘并核对摘要，没有重绘图像、DOM 合成截图或硬编码模型事件。

这里没有执行官方 Ubuntu setup，没有运行 Helljumper 执行器，也没有调用官方 evaluator。测试是这两张真实截图的明确持帧回放，不能解释成真实连续视频，更不能替代 OSWorld 任务得分。

[实际 INT4 诊断输出](../benchmarks/integration/osworld-052-observer-int4-run2.json)包含 8 次真实推理更新：

| 检查 | 实际结果 | 边界 |
|---|---|---|
| 原始权重身份 | 完整 manifest 校验后加载，语言线性层显式量化 INT4 | 不代表 BF16 已运行成功 |
| 页面比较 | 输入框从空值到 Paris 时，真实比较输出 `Yes` 并刷新 | 只有这一组变化 |
| 缓存问答 | 首屏答 `Where are you going?`；变化后答 `Paris`；下一次答 `The destination search field shows Paris.` | 不是任务完成 |
| 追问视觉编码 | 3 次追问均为 0 | 只覆盖这次执行 |
| 追问状态隔离 | 每次追问前后，实际 24 层流式状态摘要一致 | 不是上游 CUDA 数值等价 |
| 指令锚点、首屏淘汰 | 锚点无视觉 token，第一视觉轮次实际淘汰 | 未代替长期资源测量 |
| 主动观察 | 8 次原生观察均为 Silence | 变化识别来自比较，具体文字来自缓存追问；主动报告能力仍弱 |
| 官方任务分数 | 未执行，记录 null | 没有写成 0 分或通过 |

第一次执行在第 6 次更新后，记录工具的 NumPy bfloat16 buffer 转换失败，[原失败报告](../benchmarks/integration/osworld-052-observer-int4.json)保留。修正为保留源 dtype、无损转换 BF16 数值到 float32 后再做状态摘要，才执行了上面的第二轮。

真实异步 Backend 另完成了 generation 1 → 2 的排队任务取消与新任务更新，[原追问运行](../benchmarks/integration/osworld-052-queue-int4.json)及[字段优先追问运行](../benchmarks/integration/osworld-052-queue-field-probe-int4.json)均未观察到切换后的旧代事件。这只验证排队代次切换，不证明推理中途取消、物理用户接管或动作取消。首轮尝试曾在模型输出前被真实内存压力拦截；其 JSON 被重试覆盖，保留的是[明确标注的失败摘要](../benchmarks/integration/osworld-052-queue-int4-attempt1.json)，不是完整原始报告。复验脚本现在要求新输出路径，拒绝覆盖已有证据。

复现入口（须先准备固定版本源码与经校验的 052 task 文件）：

```bash
.venv/bin/python -m benchmarks.osworld.preflight --task 052 \
  --out runs/osworld-052-preflight.json
.venv/bin/python -m benchmarks.osworld.replay_observer \
  --capture-manifest benchmarks/osworld/captures/052-native/input.json \
  --bits 4 --out runs/osworld-052-observer-int4.json
```

## 补充详情面板诊断

[真实 INT4 输出](../benchmarks/integration/efficientstream-page-policy-v3-int4.json)完成 12 次更新。两种不同变化分别问“B的详情变了吗?”、“报价详情面板显示的信息变了吗?”，比较都回答 Yes 并刷新，8 次追问额外视觉编码均为零。刷新前比较与更新后缓存回答分开记录。

仍有明确语义错误：B 金额从 10000 改为 12000 后，中性问题“报价详情面板当前显示哪个供应商，金额是多少？”误答为“供应商C，金额12000元”。因此没有把机制检查的 true 当作语义通过。原生标签、解释与历史变化问题也不能仅凭缓存更新成功就判定正确。

[BF16 尝试](../benchmarks/integration/efficientstream-page-policy-v3.json)在取得模型输出前触发了实际 pressure level 2，记录为失败。没有用 INT4 结果覆盖该记录。

## 官方 Ubuntu 评测的实际阻塞

[最终实际预检](../benchmarks/integration/osworld-052-preflight-final.json)记录了固定 release/task/evaluator 源码、真实权重校验、内存测量、依赖导入、Docker 和磁盘检查。当前未具备完整运行环境：

- 官方 guest disk 尚未下载，Docker daemon 未运行，当前 Python 环境的官方 runtime 导入也需按预检结果补齐。
- 可用磁盘约 16 GiB；固定系统盘压缩包本身为 14,891,811,084 字节，解压、容器和写入层另需空间。没有开始一个明知无法完成解压与运行的大下载。
- CLI 下载授权与浏览器读取能力分开；052 本身不需要单独素材文件，其 task 已验证，其他题目的定义与素材仍需逐项准备。

当前没有新的 OSWorld completion rate、官方 evaluator 分数、动作成功或成功耗时。已有远端失败成绩保持历史身份。

环境补齐后，先以 `--task 052 --mode hybrid --model efficientstream-mlx` 独立运行，按需要显式选择 `--bits 16` 或 `--bits 4`，启用 `--record-model-text` 和本地 `--review-dir`，保留官方 setup/evaluator，再扩大到固定流式题单。不同精度分别报告，不混算；模型主动报告、缓存追问、历史观察与当前观察分别统计。

## 工程检查

现有本机环境执行 `pytest -q`：43 passed；`ruff check .` 和 Python 编译检查通过。测试只覆盖各自的调度、图像、解析、评分和实际 AppKit 检查。新旧观察分类的工程检查不能作为动态 OSWorld 任务通过证据。未重新宣称干净环境 uv lock 完整安装成功。
