# EfficientStream 在 24 GB Mac 上的运行与语义对照

2026-12-20，M4 Pro，MLX 0.32.5 / mlx-vlm 0.8.5。**紧凑配置已跑通真实视频、缓存问答和三次 TravelHub 实时输入流程。语义判断还不足以决定能否继续操作。**

## 直接运行

仓库根目录，使用已装好依赖的 Python 3.12 环境和本地校验过的权重。以下命令已实跑两次，不需要网页、VM 或录屏权限：

```sh
.venv/bin/helljumper bench replay --backend efficientstream-mlx --bits 4 --compact \
  --video runs/efficientstream-runtime/live-02.mkv --fps 4 --chunk-ms 500 --fast \
  --instruction 'Observe the visible interface without predicting future actions.'
```

`runs/` 是本机实验数据，不随 Git 分发。这里的 MKV 来自 `live-02` 的真实帧，逐帧核对了 RGB 和时间戳；可换成自己的视频。离线采样 48/48 帧，28 次更新，丢块 0，处理时间 5.51、5.52 秒（不含初始化；不是 GUI 操作耗时）。原始输出 `cli-01.jsonl`、`cli-02.jsonl`。`watch`、`assist --mode stream` 同样可显式传 `--bits 4 --compact`。原生桌面输入链路不在这次浏览器诊断的验收范围内。

## 内存与稳定性

原有 `--bits 4` 只量化语言线性层。共用输入和输出的词表有 248,320 × 1,024 个 BF16 元素，占 508,559,360 字节。`--compact` 在其余参数求值前先把它变为 INT8（group 64），释放转换临时缓存。语言线性层仍是 INT4，视觉塔精度、视频分辨率上限和缓存策略相同。没有隐式切换精度。保留启动前 4 GiB 加载余量、1 GiB 安全量、5% 下限和 macOS 压力等级 1 的要求。之前的异常是系统压力等级 2 触发主动停止，并非已证实模型用光了 24 GB。两批实验系统负载不同，不能证明仅靠节省的内存解决了所有压力情况。

固定模型 `ahmedheakl/EfficientStream-0.8B`，revision `a21fc245c09b9f65e466e5d7b9c08e86eb57f6e1`。`model.safetensors` SHA-256 `bbadf74723512d665787ff301bb4e62017095293182b7ebcd47665c94f8ee202`，加载时验证[清单](../src/helljumper/models/manifest.json)。以下内存是 MLX 分配量，使用十进制 MB，不是整机已用量。

| 真实输入 | 原配置 | 紧凑配置 |
|---|---:|---:|
| 权重加载后活跃内存 | 990.65 MB | 752.27 MB |
| 同 120 帧录屏峰值 | 1,627.67 MB | 1,388.32 MB |
| 同 120 帧每次更新中位数 | 349.56 ms | 359.18 ms |

原始对照 `runs/travelhub-abc/events-03.json` 和 `runs/efficientstream-runtime/compact-01.json`：逐项比较 60 次更新的帧号、原生输出及比较记录，一致。紧凑配置主要省内存。另一次按原时间重放完整 130.153 秒录屏，462 帧全部到达，231 次更新，0 个 gap；MLX 活跃量 799.71–867.12 MB，峰值 1,389.32 MB；194 次页面刷新，231 次原生输出全为 `</Silence>`。刷新不能充当主动语义通知。原始数据 `full-01.json`，只对前 120 帧计事件分数。

## 实时操作与主动缓存查询

按照[上轮实验](travelhub-reuse-2026-12-20.md)的独立兼容站和隐藏浏览器驱动执行。三轮各自冷启动并在首次真实更新后开始决策。两次远程视觉定位、两轮纯文字规划和像素跟踪仍负责操作。额外的独立缓存读取没有提供城市名，也没有授权点击。每次均人工核对了空输入、展开菜单、输入 Paris、选中后菜单关闭且 Paris 保留的画面。实验只证明这些组件能同时运行。

| 运行 | 输入帧 / 模型更新 | 峰值 MB | 首帧至结束 | 空框、输入后、选择后的实际回答 |
|---|---:|---:|---:|---|
| live-01 | 72 / 36 | 1,369 | 22.64 s | Where are you going? / Paris / Paris |
| live-02 | 48 / 24 | 1,324 | 15.23 s | Where are you going? / Paris / Paris |
| live-03 | 62 / 31 | 1,369 | 19.51 s | Where are you going? / Paris / Paris |

9 次读取均有源帧、时间戳、generation 和 commit，额外视觉编码均为 0，延迟中位数 262 ms。空框问题要求输出 `EMPTY`，模型三次都复述占位符，严格判错。日志中的 `available` 只表示回答完整且满足时效要求。`review/review.png`、`review/metrics.json` 及各自 `events.jsonl` 在 `runs/efficientstream-runtime/` 下。

## 语义对照：能否用缓存替代一次远程判断？

预先标注[13 个检查点](../research/travelhub_semantic.json)。同一问题：网页模态层使背景变暗且阻挡操作时返回 `BLOCKED`，否则抄录目的地框内实际显示的原文（**这道题明确要求保留占位符**），不确定返回 `UNKNOWN`。严格逐字比较，不从自由文本中事后提取答案。Terra 独立读取终点帧并以 JSON 返回，EfficientStream 每个样本新建 generation，依序提交截至同帧的 2–8 帧，再从已提交缓存提问；不传标注或额外图片。原始帧 SHA-256 相同，模型各自的缩放、历史和输出格式不同。两段录像、同一站点，6 个遮挡点来自同一个移动弹窗，不是独立任务或跨站泛化测试。

| 读取器 | 精确命中 | 无遮挡误报 | 有遮挡漏报 | 读取中位数 |
|---|---:|---:|---:|---:|
| gpt-6.1-terra | 13/13 | 0/7 | 0/6 | 3,472 ms |
| EfficientStream 线性 INT4 + 原词表 | 6/13 | 5/7 | 0/6 | 87 ms |
| EfficientStream 线性 INT4 + INT8 词表 | 6/13 | 5/7 | 0/6 | 78 ms |

两个本地配置答案逐项相同。除 5 个误报外，另外 2 个包含正确字段内容，但附加解释不符合输出要求。本地 78 ms 只算缓存提问，计入短片段读取、编码和更新的中位数为 1,395 ms；远程整轮中位数为 3,496 ms。不应将缓存提问耗时比例换算成任务加速比。这组结果不支持让当前模型代替远程判断或直接阻断操作。原始结果 `terra-01.jsonl`、`original-01.jsonl`、`stream-01.jsonl`。

## 研究复现

回放与语义实验要求原始数据和清单摘要匹配。实时实验需先按[浏览器实验说明](travelhub-abc-2026-12-20.md)启动兼容站和驱动。命令分别独立执行，输出目录不能重复使用。

```sh
.venv/bin/python -m research.travelhub_events --compact --full-stream --out runs/recheck/full.json
.venv/bin/python -m research.travelhub_pair --arm observer --compact --reuse --query-field --out runs/recheck/live
.venv/bin/python -m research.travelhub_semantic --arm stream --out runs/recheck/stream.jsonl
.venv/bin/python -m research.travelhub_semantic --arm stream-original --out runs/recheck/original.jsonl
.venv/bin/python -m research.travelhub_semantic --arm terra --out runs/recheck/terra.jsonl
```
