# MiniCPM-o 4.5 MLX 4-bit 同题复测

**单问弹窗正确 12/12，合并核验却漏掉了全部 3 次阻挡。** 当前不能用它替代远程核验。保留原生 `assist` 的默认配置，本轮只回放录屏，没有执行桌面操作。

> 后续已按相同的单帧提交方式补测 1、2 FPS，并分开测量视觉编码、缓存写入、比较和状态报告。见[分阶段实测和原图](minicpm-stages-2026-12-21.md)。

## 对照方法

在同一台 M4 Pro 上使用 `andrevp/MiniCPM-o-4_5-MLX-4bit`，版本 `2f69d71c5aa81cc5ccc2fd1918b921e611c058db`，校验全部 23 个文件。使用项目的 MLX 视觉流适配器。复用[上一轮](travelhub-plan-2026-12-21.md)的[问题、时间限制和评分规则](../research/travelhub_plan.json)及[输入和标注](../research/travelhub_plan_inputs.json)。对照数来自上一轮，未重跑 EfficientStream 和 Terra。两轮方案和输入摘要相同。本次未按回答调提示词或增加例外规则。

住宿、景点、机酒各 4 个检查点，每点提交 2 帧再提交 1 帧，同页延续缓存、跨页重置。共 36 帧、16 份不同图像。像素上限同为 230400，按各自模型网格缩放。MiniCPM 实际编码 630 × 350。每点先问复合核验，再独立问三道诊断题。48 次追问均正常结束，读取对应的同一帧和缓存提交，额外视觉编码为零。[逐条记录](../benchmarks/integration/travelhub-minicpm-2026-12-21.json)将刷新前的比较回答与提交后的四个答案分开保存。适配器在首次加载和 11 次刷新时主动提问，14 条 Observe 不能作为模型自主发现变化的证据。

## 答案正确数

| 问题 | 0.8B 紧凑版 | MiniCPM | 去掉住宿页后 0.8B | 去掉住宿页后 MiniCPM |
|---|---:|---:|---:|---:|
| 有阻挡弹窗吗 | 3/12 | 12/12 | 2/8 | 8/8 |
| 抄录框内原文，含占位符 | 7/12 | 6/12 | 3/8 | 3/8 |
| 读取实际输入值，空框答 EMPTY | 6/12 | 8/12 | 3/8 | 5/8 |
| 有阻挡答 BLOCKED，否则抄录原文 | 3/12 | 8/12 | 2/8 | 5/8 |

原方案要替代的是最后一项。上轮 Terra 为 12/12。0.8B 在 9 个无遮挡检查点全部误报。MiniCPM 无误报，但有弹窗时依次回答 `vienna`、`Rome` 和 `Boston`，均漏报。机酒页目的地被完全遮挡时，模型读出了出发地。另一次错误是把 `City or airport` 的首字母写成小写，按原规则扣分。单问是否遮挡的答案与复合回答有矛盾时，不可据此放行。不能用事后组合答案替换实测成绩。

去掉住宿页是为了排除与旧录像重合的首页。剩余两页也已用于上轮模型对照，样本量小，不能证明对全新任务的泛化能力。

## 时间与负载

| 12 个检查点 | 0.8B 紧凑版 | MiniCPM |
|---|---:|---:|
| 仅缓存复合查询中位数 | 106 ms | 199 ms |
| 含三帧更新的单次核验中位数 | 0.84 秒 | 3.59 秒 |
| 含更新的核验合计 | 9.81 秒 | 45.21 秒 |
| 再加三道诊断题合计 | 13.86 秒 | 52.61 秒 |
| 单项核验在 2.5 秒内返回 | 12/12 | 1/12 |

MiniCPM 的 45.21 秒中，42.74 秒用于查询前的像素检查和视频更新，另计加载 3.61 秒。原评分器在四问全部结束后判断过期，MiniCPM 12/12 均过期。这里的用时从已解码画面开始计算，和按墙钟播放时的缓存年龄分开统计。

## 采样与排队

**此前把程序丢弃的 52.6% 输入帧归因于模型，证据不足。** 该比例来自绕过采样器的压力测试。1 FPS 是[本项目的采样设置](../src/helljumper/streaming/backend.py#L89)。两轮都没有测量模型的最高可持续帧率或纯视觉编码速度。

两轮均按原始时间间隔循环播放 London B，130 秒共收到 403 帧。每约 10 秒向已提交缓存追问一次，限时 3 秒。使用同一权重、问题和容量为两组的队列。前面的 48 次离线追问会等待更新完成，限时 10 秒，单独计分。

- 默认采样使用项目的 MiniCPM 采样器，每秒取第一帧，单帧立即提交。未入队的画面计为主动跳过。
- 压力测试由脚本绕过采样器，把每两帧组成一组，直接按约 3.1 帧/秒的速度入队。队列已满时，[程序清空全部等待组](../src/helljumper/streaming/backend.py#L144)，再接收新组。日志出现 106 条积压丢弃记录，每条 2 帧，共 212 帧。191 帧是这次运行实际编码的数量。

| 同一段 130 秒录屏 | 默认采样，每秒取一帧 | 压力测试，直接提交帧对 |
|---|---:|---:|
| 录像帧数 | 403 | 403 |
| 采样器主动跳过 | 273 | 0 |
| 入队帧数 | 130 | 403 |
| 程序清队列丢弃 | 8（占入队的 6.2%） | 212（占入队的 52.6%） |
| 实际编码 | 122 | 191 |
| 周期追问返回 / 超时 | 10 / 2 | 0 / 12 |
| MLX 峰值 | 6.49 GB | 6.55 GB |

默认采样下，98 次无需画面比较的常规更新耗时中位数为 564 ms，19 次包含画面比较的更新为 1843 ms，另有 5 次初始化。10 次追问返回时，缓存年龄中位数为 886 ms，最大 1317 ms。返回次数只说明及时性，未评价这段录像的答案正确率。

例如，在默认采样回放中，第 64 和第 66 帧都触发了画面比较、缓存刷新和状态报告，两次更新各用约 2.38 秒。第 75 帧到达时，第 66 帧还在处理，程序清除了正在排队的第 69、72 帧。具体帧号见逐次结果中的 `default_sampling.dropped_frames`。

两轮同时改变了采样频率和每组帧数。每轮只运行一次，差异不能全部归于某一个因素。计时包含视觉编码、缓存维护及按需生成的比较和状态报告。查询也与更新共用一个工作线程。

## 复核

本机复现包 `runs/helljumper-minicpm-sampling-2026-12-21.zip` 包含输入、日志、脚本和校验清单，不含权重。将其解压到单独的 28bc801 工作副本。下面的复核过程只读既有推理记录。

```sh
shasum -a 256 -c runs/mini21/files.sha256
uv sync --locked --python 3.12
.venv/bin/python -m research.travelhub_plan_review runs/mini21 --minicpm --default-sampling --out runs/audit.json
cmp runs/audit.json benchmarks/integration/travelhub-minicpm-2026-12-21.json
```

重新推理需要同版本的本地权重和支持 MLX 的 Mac。在新的输出目录执行。

```sh
uv sync --locked --python 3.12 --extra macos --extra mlx
mkdir runs/mini-replay
cp -R runs/mini21/frames runs/mini-replay/
.venv/bin/python -m research.travelhub_plan runs/mini-replay/frames --mode minicpm --out runs/mini-replay/minicpm.jsonl
.venv/bin/python -m research.travelhub_soak runs/mac21/london-b --seconds 130 --probe-ms 10000 --minicpm --out runs/mini-replay/soak-1.jsonl
.venv/bin/python -m research.travelhub_soak runs/mac21/london-b --seconds 130 --probe-ms 10000 --minicpm --default-sampling --out runs/mini-replay/default.jsonl
.venv/bin/python -m research.travelhub_plan_review runs/mini-replay --minicpm --default-sampling --out runs/mini-replay/report.json
```
