# TravelHub：持续观察能否让 Mac 操作更快？

**在本次目的地选择任务中，没有测到 EfficientStream 提高成功率、减少远程调用或缩短操作时间。** 三对完整实验都看到了预期终态；两组平均相差 0.255 秒，小于轮间波动。可复用的收益出现在本地目标跟踪和量化加载内存上。未把实验定位器接入原生 `assist`。

## C · 交错执行同一个短任务

macOS，Codex 内置浏览器隐藏页，1265 × 712。每轮重新加载 TravelHub，起点是空目的地。只允许聚焦、输入 Paris、点击匹配的城市候选项。没有提交搜索或预订。逐帧记录，输入回执和视觉证据分开。人工核对每轮 4 张图：空输入、展开候选、已输入且仅显示 Paris/France、选择后保留 Paris 且候选菜单消失。只说明可见终态，不推断隐藏表单状态。

| 运行顺序 | 首帧到结束 s | 视觉 s | 规划 s | 总 tokens | 本地更新 / 刷新 | 画面复核 |
|---|---:|---:|---:|---:|---:|---|
| pixel-05 | 21.746 | 15.010 | 3.009 | 23,094 | — | 符合 |
| observer-06 | 21.848 | 15.161 | 3.140 | 23,091 | 34 / 13 | 符合 |
| pixel-07 | 20.931 | 14.325 | 3.099 | 23,080 | — | 符合 |
| observer-07 | 24.877 | 18.104 | 3.198 | 23,100 | 39 / 16 | 符合 |
| observer-08 | 22.083 | 15.432 | 3.027 | 23,123 | 34 / 15 | 符合 |
| pixel-08 | 25.366 | 18.522 | 3.513 | 23,109 | — | 符合 |

每轮独立的 `gpt-6.1-terra` 视觉检测器读取 4 张关键帧，返回位置、字段值、可见候选。另一个持续会话中的同型号规划器只收到文字，先规划聚焦与输入，看到新候选后再规划选择；两次 `image_inputs=0`。模型名由 Codex app-server 返回并校验，远程权重及校验值不可见。tokens 是逐请求 `last.totalTokens` 之和，含上下文，不能直接当作费用。视觉占总时间 70.55%，文字规划占 13.87%。未计浏览器及模型冷启动，含采集传输、等待、推理和收尾。图像来自内置浏览器连续采样的 JPEG 帧，记录的是服务端接收时间；不代表原生窗口采集、遮挡条件或原生鼠标注入延迟。

两组均使用细粒度像素检测。观察组另将连续帧以双帧块提交给真实 EfficientStream，允许更新后的刷新或主动报告提前唤醒。仅在动作后等待变化期间竞争唤醒，不让 `YES` 直接批准动作或判成功。实际 9 次均由像素先触发；107 次原生输出均为 `</Silence>`，44 次缓存刷新。固定的 4+2 调用预算本身没有跳过远程验证的机制，因而本实验只检验额外唤醒能否节省等待；不能据此排除其他设计能省调用。各三轮、一个任务，不能推断通用能力、十倍提速或统计显著性。

**完整性记录**：`pixel-01/02` 传输超时，`pixel-03` 回执失配，`pixel-04` 旧单轮计划完成，`pixel-06` 端口仍被占用未启动。`observer-01/04/05` 被真实内存保护拦截，`observer-02/03` 在原先要求预判不可见候选项的单轮协议下未产生完整三步计划。旧协议与资源失败没有当成配对成功，也不能把上表解读为从首次启动起全部成功。最后一对逆序执行，增加结构校验和收尾确认。原始记录保留在本机 `runs/travelhub-abc/<运行名>/events.jsonl`；`review-01/metrics.json` 含日志摘要与 SHA-256，`review-01/review.png` 为复核图。

## A · 同一录屏的变化检测与加载优化

使用既有 TravelHub 录屏 `runs/osworld-env-20261218/native-planner-01/score/052/frames`，来自此前 Ubuntu 任务，在 Mac 上按原时间重放前 120 帧（33.595 秒），无需启动虚拟机。人工标注首页出现、下拉展开、输入 Le Meurice、结果与优惠浮层出现。只对齐时间，不评语义：源帧和送达时间均须在事件之后 1.1 秒内，单次通知只能命中一次。像素耗时为预解码 RGB 的计算时间加原帧时间；模型耗时含封片与排队，不能把二者当作相同的端到端延迟。额外通知包含真实动画与非任务变化。

| 信号 | 命中 | 额外通知 | 命中延迟 ms |
|---|---:|---:|---|
| 160×90 预览像素 | 3/4，漏输入 | 13 | 1.25、1.25、1.28 |
| 预览 + 全分辨率差分（C 使用） | 4/4 | 15 | 2.42、2.55、5.35、2.45 |
| EfficientStream 比较确认后刷新 | 4/4 | 28 | 671、677、382、666 |
| 模型原生主动报告 | 0/4 | 0 | 无 |

实际权重 `ahmedheakl/EfficientStream-0.8B`，revision `a21fc245c09b9f65e466e5d7b9c08e86eb57f6e1`，`model.safetensors` SHA-256 `bbadf74723512d665787ff301bb4e62017095293182b7ebcd47665c94f8ee202`。加载前校验[清单](../src/helljumper/models/manifest.json)；语言线性层 INT4、group 64，视觉输入 640×352（C 为 608×352），MLX 0.32.5 / mlx-vlm 0.8.5。原始输出见 `events-02.json` 和 `events-03.json`。两次均为 60 个双帧更新、33 次比较（32 Yes、1 No），帧号、时间戳、原生输出、比较记录与刷新位置逐项一致。例：第 80 帧 22351 ms，比较答 `Yes`，无额外视觉编码，原生输出 `</Silence>`，不能推断模型读懂了输入内容。

量化前延迟载入、逐层求值后，同录屏 `metal_peak_bytes` 从 1,985,882,760 降至 1,627,674,280（下降 18.0%）；这不是整机内存。单次更新中位数 348.0 → 349.6 ms，未加速。保留原内存保护、精度、文本锚点和缓存刷新策略。

## B · 定位、移动与遮挡

`grounding-01.jsonl`：独立 Terra 检测器在 5 个静态检查点上的位置或拒绝均符合标注，耗时 4.80–14.34 秒。`seed-01.jsonl`：第 112 帧检测到优惠浮层 Close，返回归一化 `(432,622)`，映射到 `(829,671)`，耗时 8372 ms。`tracking-01.json`：此后 98 帧只使用首次定位的图像块，OpenCV 归一化相关匹配，要求分值 ≥ 0.85 且比非邻近次优点高 ≥ 0.10；每帧计算中位数 10.35 ms，不含解码。独立人工检查点中，10 个可见位置命中 9 个，第 145 帧按钮上沿被裁切，拒绝定位。5 个完全遮挡位置全部拒绝，重新出现后恢复匹配。标注框只用于计分。这里是离线同尺寸回放，初始定位完成时目标可能早已移动；没测实时追赶、外观变化或同款控件消歧，也没有点击浮层。

## 复现与决策

在仓库根目录、已安装项目及 `macos,mlx` 依赖的 Python 3.12 环境运行。跟踪另需 [OpenCV 和 NumPy](../research/requirements-tracking.txt)。所有输出使用新路径，不覆盖旧结果。A、B 需要上面列出的原始帧和校验一致的清单；缺失时不生成替代输入。

```sh
python -m research.travelhub_events --out runs/recheck/events.json
python -m research.travelhub_grounding --out runs/recheck/grounding.jsonl
python -m research.travelhub_grounding --labels research/travelhub_motion.json --out runs/recheck/seed.jsonl
python -m research.travelhub_tracking --seed runs/recheck/seed.jsonl --out runs/recheck/tracking.json
python -m research.travelhub_pair --arm pixel --out runs/recheck/pixel-01
```

C 使用 TravelHub `9b664c60c040d4d5f709367a616bf21b2f0765ff` 的单独兼容构建。原站 18521 在内置浏览器会跳转，副本 `.local/osworld/travelhub-iab/src/Router.tsx` 将 `void setupDevtoolGuard();` 改为 `if (process.env.NEXT_PUBLIC_HJ_IAB_TEST !== '1') void setupDevtoolGuard();`。在副本执行 `NEXT_PUBLIC_HJ_IAB_TEST=1 npm run build`，再 `npm run start -- --hostname 127.0.0.1 --port 18523`。表单逻辑不变；这不是官方评测。

每次启动一个 `travelhub_pair`，另一个实验臂使用 `--arm observer`，换新目录。内置浏览器 REPL 建立两个隐藏 tab：`hub` 指向 `http://127.0.0.1:18523/`，`bridge` 指向 `http://127.0.0.1:18524/`。每轮刷新两页，用[驱动函数](../research/travelhub_driver.js)调用 `await runTrial(hub, bridge, state)`，每轮 `state` 初值 `{id:0}`，分段时保留同一对象。仅记录页通过表单传输帧；TravelHub 使用图像坐标点击与焦点输入，浏览器工具要求的 AX 状态读取不参与定位、决策或判分。`awaiting_review` 只代表待复核。用 `python -m research.travelhub_review --out runs/recheck/review <按顺序列出两轮规划的完整运行目录>` 提取计时与核对图，另查所有失败日志。

下一步优先让本地跟踪在同一控件未变化时复用定位，遇到遮挡、低置信度或内容变化再重新定位；对值和操作结果仍需新画面证据。对比是否减少远程视觉调用、漏检和误点，再决定是否进入原生路径。现有结果不足以把 EfficientStream 当作坐标来源或成功裁判。
