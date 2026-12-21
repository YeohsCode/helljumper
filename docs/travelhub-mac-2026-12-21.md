# 64 GB M4 Pro 上的 TravelHub 复测 · 2026-12-21

**目的地选择的三组配对全部节省了时间。** 保留首次视觉定位和输入后的候选识别，在本地验证聚焦和选择结果，平均耗时从 54.27 秒降至 36.31 秒。跟踪器遇到相同按钮时可能跟错对象。新实验把酒店名等文字一起定位，复用前再检查这部分画面是否仍然一致。

[逐轮指标、原始回答和输入摘要](../benchmarks/integration/travelhub-mac-2026-12-21.jsonl) · [上一台 Mac 的报告](travelhub-reuse-2026-12-20.md)

## 1. 哪一步省了时间

使用同一 TravelHub 版本和[独立兼容构建](travelhub-abc-2026-12-20.md)，Codex 内置浏览器后台页，截图 1265 × 712。各轮重新加载，Terra 视觉定位器返回坐标，持久 Terra 规划会话只收文字，每轮规划两次。只选城市，不搜索或预订。每轮独立核对空框、展开菜单、输入后候选、选中后菜单关闭且城市保留的四张画面。12 轮计划内尝试都达到可见终态。这里没有检查网站内部状态。

| 组合 | London 秒 | Tokyo 秒 | New York 秒 | 平均秒 | 视觉请求 | 平均总 token |
|---|---:|---:|---:|---:|---:|---:|
| A · 远程校验 | 52.658 | 53.197 | 56.969 | 54.275 | 4 | 43,010 |
| B · 本地复核聚焦和终态 | 32.992 | 42.420 | 33.532 | 36.315 | 2 | 28,139 |
| C · A 加紧凑观察器 | 51.574 | 53.704 | 49.883 | 51.720 | 4 | 43,022 |
| D · B 加紧凑观察器 | 29.610 | 36.339 | 34.212 | 33.387 | 2 | 28,135 |

- A → B 用时减少 33.1%，约 1.49 倍，token 减少 34.6%。视觉请求累计均值从 37.56 降至 20.03 秒，规划从 13.35 降至 12.30 秒。C → D 约 1.55 倍。均未达到 2 倍目标。
- 四组都用像素变化唤醒。C、D 加入真实 EfficientStream，403 次更新中有 122 次刷新，全部原生输出为静默，18 次动作均由像素先唤醒。观察器没有少发请求。D 比 B 快的几秒落在远程请求波动范围内。
- 顺序为 London BA、Tokyo AB、New York BA，随后 London CD、Tokyo DC、New York CD。单个城市每组一次，远程服务负载、并行离线实验和运行顺序均会影响用时。首帧到记录结束，包含采集与传输，排除冷启动。总 token 含上下文，不等于账单。基线有像素唤醒，未单测完全不使用像素的 Terra。模型由 app-server 回报为 `gpt-6.1-terra`，远程权重不可见。
- 12 段记录用真实错序帧挑战聚焦、候选、终态检查，60 次均拒绝。另有两轮不计入均值。视口设置未改变实收尺寸，Tokyo 按原布局重测。独立副本中把 body 设为 1024 px 居中后，New York 输入框缩窄并右移，复用仍成功。两轮实收画面均为 1265 × 712，未证明真实窗口缩放或运行中变尺寸可用。
- 实跑后，候选匹配从词前缀收紧为完整城市名和非空国家，14 轮原始候选均重新检查通过。新提示未重新做在线计时。

## 2. 相同按钮为什么会跟错

日期、访客、目的地修改、搜索与排序由测试人员通过内置浏览器操作以采集输入。将人数从 2 改到 3，选择 1 月 5 日至 7 日，修改 Tokyo 为 Lo 后选择第二项 Barcelona；另从 Paris 结果打开 Le Meurice 详情。关闭移动广告时使用了浏览器的可访问按钮。采集操作不计为模型执行成功。跟踪器只收到真实截图和独立 Terra 首次视觉定位，检查点标注仅用于评分。没有执行任何预测的酒店按钮点击。

1. 初始组独立定位 5 次，随后 26 个检查点中 23 个符合标注。移动 Close 在 15 个后续可见位置中命中 14 个，有一帧贴近上沿时拒绝。原始 60 × 30 模板也拒绝了悬停加号和相似日期。
2. 在本地模板分数至少 0.85 但不唯一时，尝试用 256 × 128 和 256 × 256 邻域区分原位置，保留 0.10 分差。它找回了日历数字，但在新录屏上把原位置的 3 月 4 日错当成了已移到左侧的 2 月 4 日。普通模板还将页首和页脚的 Go 混淆。相关度达 0.994 仍可能是错的。
3. [带参照文字的实验](../research/travelhub_anchors.py)要求同一帧中同时定位控件和所属文字。复用前检查参照点周围 80 × 24 灰度块，出现超过 40 的灰度差、纹理不足、尺寸变化或控件位置不明确就拒绝。只适用于静止目标，移动后需要重新定位。参照文字由实验者指定，未自动生成。

| 后续检查点 | 普通模板 | 一次请求定位控件和参照文字 |
|---|---|---|
| 人数、房间、翻月、Python 文档页首搜索，11 个 | 4 个正确，5 个漏定位，2 个错误位置 | 10 个正确，移到左侧的 2 月 4 日拒绝，0 个错误位置 |
| 新录制的酒店结果，9 个 | 3 个正确，另有 6 个不应返回的位置 | 2 个正确位置，7 次正确拒绝 |

前 11 个用于发现问题和修订方法。后 9 个在修订后单独采集。将酒店名作为参照后，在同一家酒店仍排首位时保留位置；低价排序换酒店、五帧同一浮层遮挡、进入详情后均拒绝。合并请求共用 5 次初始识别，5 个控件落点均正确，后续 20 个检查点无需再发图。各组帧高度相关，不能据此推断通用误点率。锚点本身误读、透明遮挡及局部内容更新仍需新测试。

## 3. 语义误报和静默

权重为 `ahmedheakl/EfficientStream-0.8B`，revision `a21fc245c09b9f65e466e5d7b9c08e86eb57f6e1`，加载时按[清单](../src/helljumper/models/manifest.json)校验。MLX 0.32.4，mlx-vlm 0.8.5。以下为[离线诊断](../research/travelhub_matrix.py)。每个检查点重新建立 generation，单帧提交时按时间补齐，所有追问从同一提交缓存分支读取。单帧诊断不代表连续视频执行。17 组共 178 个配置与画面组合，774 次缓存问答，额外视觉编码均为 0。

| 严格匹配复合问题 | BF16 | INT8 | INT4 | INT4 紧凑 |
|---|---:|---:|---:|---:|
| 本机旧 052 录像关键帧，6 个无遮挡，4 个有遮挡 | 2/10 | 2/10 | 4/10 | 4/10 |
| 三个新城市，各 4 帧，均无遮挡 | 12/12 | 12/12 | 0/12 | 0/12 |
| Paris 首页、移动广告和关闭后的排序，5 个无遮挡，5 个有遮挡 | 5/10 | 5/10 | 5/10 | 5/10 |

复合问题要求有遮挡答 BLOCKED，其余逐字抄录目的地框，包括占位符。最后一行总分相同，失误方向相反。BF16 和 INT8 对 5 帧广告全部漏报，两个 INT4 配置对广告全命中，但弹窗关闭后 4 帧仍报阻挡。新城市普通 INT4 误报 9 次，紧凑版误报 8 次。单独压缩词表无法解释全部差异。

- 单问遮挡时 178 次均输出 `Yes`。忽略大小写后，120 个无遮挡条件全部误报。单问可见原文时，新城市 BF16 和 INT8 均为 12/12，两个 INT4 为 9/12。要求空值答 EMPTY 时四档均为 6/12，都没有正确处理 6 个空框。定位问题 178 次均未得到可用的结构化坐标。
- 旧 052 的 BF16 编码从 640 × 352 增至 960 × 512、1280 × 704，复合问题分别为 2、2、4 个命中，仍未识别遮挡。提交至多 4 个历史检查点也只有 2/10。Paris 新画面比较至多 1、2、8 个检查点，均为 5/10。历史是稀疏关键帧，受到正常缓存刷新和时窗淘汰影响。新 Paris 画面使用接收文件的相对落盘时间，不作实时延迟测量。
- [上游对照](../research/travelhub_reference.py)使用上游 Model.second、Model.forward 与 fork，将本地副本设备由 CUDA 改成 CPU，PyTorch 2.8.0、torchvision 0.23.0、transformers 5.14.1，BF16、SDPA。使用相同的项目提示和提交顺序。10 次首词均为静默，42 个回答中 36 个与 MLX 逐字一致。5 个定位回答和 1 个复合回答有差异。相同的全 Yes 偏差在 CPU 上复现，不能只归因于 MLX。没有跑官方 CUDA 评测、检索或完整上游问答流程。
- [静默对照](../research/travelhub_captions.py)将 London 的 103 帧按双帧分块，BF16 交叉比较默认提示与上游字幕提示、正常刷新与离线禁用刷新。每种 52 次更新，208 次全部静默。上游提示仍走项目文本锚点协议。单独调整刷新和提示未唤起报告。在线默认策略保持原样。

## 4. 连续运行

紧凑模式（`--bits 4 --compact`）在同一会话里按原始接收间隔循环回放 London B 的 103 帧。初始化后连续运行 1,800.13 秒，提交并编码 5,569 帧，零丢帧。2,785 次更新全部输出 `Silence`，其中 918 次刷新缓存。MLX 峰值为 1,367 MB（十进制），不含其他进程。

更新耗时中位数 330 ms，P95 为 656 ms。从每次更新末帧的计划播放时间到收到输出，延迟中位数 335 ms，P95 为 679 ms，最长 1,182 ms。同期还有其他实验运行。这次长测验证了重复短片在该负载下的运行稳定性，未覆盖连续 30 分钟的不同桌面任务。

## 5. 复现与边界

原始记录在 `runs/mac21/`，不随 Git 分发。本机的 `runs/helljumper-2026-12-21.zip` 包含录像、实验脚本、标注及逐文件 SHA-256 清单，不含模型权重、虚拟环境或 TravelHub 站点。跨机复查时，将其解压到单独的 `28bc801` 干净工作副本根目录，保留隐藏目录 `.local`。旧帧在 `.local/osworld/terra-minicpm-052-16/planner/review/1`，按[预先核对的摘要](../research/travelhub_mac21.json)读取。第二、三批标签分别在 `runs/mac21/holdout.json`、`runs/mac21/results.json`。

以下示例在仓库根目录运行。首次使用时先校验解压文件并准备 Python 3.12 环境。已有权重可通过 `HELLJUMPER_MODELS` 指定模型目录的上级目录。没有权重时按[项目说明](../README.md)下载 `efficientstream-mlx`。上游 CPU 对照使用单独环境和包内改为 CPU 的 `streaming_qwen/model.py`。

```sh
shasum -a 256 -c runs/mac21/files.sha256
UV_PROJECT_ENVIRONMENT=.local/all uv sync --locked --python 3.12 --extra mlx --extra macos
uv pip install --python .local/all/bin/python -r research/requirements-tracking.txt
uv venv --python 3.12 .local/ref21
uv pip install --python .local/ref21/bin/python torch==2.8.0 torchvision==0.23.0 transformers==5.14.1
mkdir -p runs/recheck
```

复跑时请使用新的输出路径。以下命令中，`travelhub_anchors` 会向 Terra 发送种子截图，其余实验可在本地完成。

```sh
.local/all/bin/python -m research.travelhub_matrix --bits 16 --out runs/recheck/old.jsonl
.local/all/bin/python -m research.travelhub_matrix --bits 4 --compact --labels runs/mac21/holdout.json --frames runs/mac21 --out runs/recheck/cities.jsonl
.local/all/bin/python -m research.travelhub_matrix --bits 16 --history 8 --labels runs/mac21/results.json --frames runs/mac21/controls --out runs/recheck/results.jsonl
.local/all/bin/python -m research.travelhub_soak runs/mac21/london-b --seconds 1800 --out runs/recheck/soak.jsonl
.local/all/bin/python -m research.travelhub_context runs/mac21/hold-controls.jsonl runs/mac21/controls --out runs/recheck/context.json
.local/all/bin/python -m research.travelhub_anchors runs/mac21/search-controls.jsonl runs/mac21/controls --joint --out runs/recheck/joint.jsonl
PYTHONPATH=.local/reference/efficientstream/qwen35 .local/all/bin/python -m research.travelhub_captions runs/mac21/london-b --out runs/recheck/caption.jsonl
HF_HUB_OFFLINE=1 PYTHONPATH=src:.local/qwen21 .local/ref21/bin/python -m research.travelhub_reference runs/mac21/bf16.jsonl --out runs/recheck/ref.jsonl
```

实时复测使用[原有驱动](../research/travelhub_driver.js)，每轮指定与 Python 端一致的 city、port 和初始 id 0。A、B 用 `--arm pixel`，C、D 用 `--arm observer --compact`，B、D 加 `--reuse`。跟踪使用 OpenCV 5.0.0。独立控件检测可用 `research.travelhub_controls` 的 initial、holdout、results 三组。控件检测和联合定位会调用真实 Terra。实验结果绑定执行时的代码摘要，后续格式整理及诊断选项追加会改变脚本摘要。

本机只识别到一块主屏。未启动原生副屏窗口，未向系统发送键鼠事件，未验收原生 `assist`。下一步先用新任务检验参照文字能否可靠选择、移动或遮挡时能否及时停止，并计入重新定位成本。保留原生视频缓存和持续文字规划边界。
