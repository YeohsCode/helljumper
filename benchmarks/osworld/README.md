# OSWorld 2.1 · macOS 上的 Docker 评测

当前优先使用 EfficientStream-0.8B。新的[修复与验证记录](../../docs/efficientstream-repair-2026-12-18.md)包含 052 原站点截图上的真实 INT4 推理和官方环境预检；截图回放没有官方任务分数。下文 MiniCPM 和其他正式任务数字均为远端历史记录。用 `--mode planner` 可单独运行决策模型。

OSWorld 2.1 [完整题单](all.json)有 108 题，其中 82 题列入[无需外网分组](https://github.com/xlang-ai/OSWorld-V2/blob/osworld-v2.1/evaluation_examples/test_v2_offline_no_internet.json)。Helljumper 首轮从 108 题中选取[流式交互分组](https://github.com/xlang-ai/OSWorld-V2/blob/osworld-v2.1/evaluation_examples/streaming_interaction.json)。[官方定义](https://osworld-v2.xlang.ai/)强调观察和执行之间仍在变化的画面。[Skydive 发布说明](https://openai.com/index/meet-skydive/)公布了 OSWorld 2.1 的耗时与完成情况，没有列出逐题清单或运行环境。六题单独报告，完整评测按 108 题统计。当前 host.py 支持运行六题或用 `--task` 指定其中一题，prepare.py 支持两种题单。

## 当前对照

第 052 题分别运行了 [6 次调用](052-minicpm-6.json)和 [16 次调用](052-minicpm-16.json)两轮。每轮包含 MiniCPM + Terra、Terra 单独决策和 EfficientStream + Terra。详见[结果与移动弹窗分析](../../docs/minicpm-plan.md)。

## 历史记录

[052 旧版 EfficientStream 混合模式实跑](052-hybrid.json)记录了 6 次 GPT‑6.1 Terra 调用和 2 次实际点击，得分 0。[决策与拦截明细](../../docs/decision.md#osworld-052-实跑)列出本轮的限制和流式观察结果。

[052 画面变化唤醒对照](052-terra-wake.json)已完成。两个模式各等 1 次、执行 3 次点击、得 0 分。两组都在 6 次调用后结束。6 对画面的本地回放查出 2 条旧观察，采集端已增加即时失效检查。

[052 同预算对照](052-terra-paired.json)已完成。两组各调用 GPT‑6.1 Terra 6 次，得分均为 0。单独决策组执行 1 次点击，混合组 6 次均等待。混合组每次都拿到了视频缓存追问文字，主动报告仍为 0。两组的决策中位耗时分别为 6.799 和 5.817 秒。

在 Apple Silicon Mac 上使用 OrbStack，启动[官方 2.1 运行镜像](https://github.com/xlang-ai/OSWorld-V2/blob/osworld-v2.1/benchmark_releases/osworld-v2.1.json)和匹配的 Ubuntu x86 系统盘。Mac 端运行 Helljumper。Ubuntu 运行 Chrome 和桌面应用。Mac 运行官方任务初始化、对应的网站服务和评分代码。

[本机实测](mac-docker-display.json)使用 M4 Pro、OrbStack 和已校验的 14.89 GB 官方系统盘归档。QEMU 默认 CPU 型号 `max` 下，GNOME Shell 两次因 LLVM 的 64 位代码生成错误退出。改为 `Nehalem-v1` 后，Ubuntu 桌面正常显示。端口只绑定到本机回环地址。

官方截图请求等了 60 秒仍未返回，WebSocket 取帧也超时。通过容器内的 [QEMU 显示输出](display.py) 可以持续读取 1920×1080 的画面。Mac 端按 4 FPS 请求画面，以 1280×704 送入本地 EfficientStream-0.8B，使用只观察指令。两组分别采集 20 帧，帧率按首尾之间的 19 个间隔计算。

| 采集方式 | 实收 FPS | 流式更新 | 新编码帧 | 补齐帧 | 复用帧 |
|---|---:|---:|---:|---:|---:|
| QEMU VNC | 1.57 | 16 | 20 | 12 | 0 |
| QEMU 直接读屏 | 3.89 | 10 | 20 | 0 | 0 |

两组模型回复均为 `None`。另用官方 PythonController 发送 `Ctrl+Alt+T`，控制器在 7.21 秒后返回，读屏确认终端窗口已打开。正式任务由评测入口载入题目、执行动作并调用官方评分器。

[视频接收端](agent.py)把每张来宾截图交给决策层。MiniCPM 每秒取第一帧，收到后立即编码。EfficientStream 等待第二帧最多 500 ms，超时后编码已有帧并记录补齐帧数。相邻输入相隔超过 1.5 秒时，EfficientStream 重置上下文。

[上游启动代码](https://github.com/xlang-ai/OSWorld-V2/blob/osworld-v2.1/desktop_env/providers/docker/provider.py)在缺少 KVM 时设置 `KVM=N`。[本机适配](docker_boot.py)使用 TCG 软件模拟、4 核、4 GiB 内存和用户态网络，显式转发端口。每次用只读底盘和独立写入层，容器退出时移除写入层。任务耗时单列主机和加速模式。

### 系统盘与桌面验证

在项目根目录执行。已有下载任务时从当前日志查看状态，下载器以文件锁避免重复写入。

```bash
export DOCKER_HOST="unix://$HOME/.orbstack/run/docker.sock"
"$HOME/.orbstack/bin/docker" pull --platform linux/amd64 happysixd/osworld-docker@sha256:0e6497a9295647cf05bf2b2af522fdd79bdeba2737595259cab310a3bcf6baa9
.local/all/bin/python benchmarks/osworld/docker_image.py
.local/all/bin/python benchmarks/osworld/docker_boot.py --capture display --out runs/osworld-boot
```

[下载器](docker_image.py)按 32 MiB 分块，按块内字节续传，核对归档 SHA-256 和 ZIP 校验值。系统盘保存在 `.local/osworld/upstream/docker_vm_data/`。

用 `--capture display` 时，启动验证先确认 GNOME Shell 服务处于活动状态，再从 QEMU 取得 1920×1080 截图与连续 4 帧。用 `--capture websocket` 时，先取官方截图，再从 WebSocket 连续解码 4 帧。每张图至少要有 0.5% 的像素与最常见灰度值相差超过 4 级，以排除只有光标的黑屏。成功后 `report.json` 记录 `stream_ready` 和各帧到达时间，`desktop.png` 与 `stream.png` 分别保存首张截图和第 4 帧，供人工核对桌面内容。

### 正式运行

先获取任务定义，核对实际调用的应用、初始化、评分函数和站点。逐项检查现有环境，确认缺少且本轮确实用到的依赖后再补装。资源清单为 JSON 数组，每项是核对过的文件相对路径。只有任务依赖模拟站点时才部署对应站点并设置 `WEBSITE_HOST_SUFFIX`。

```bash
.local/all/bin/python benchmarks/osworld/prepare.py
# 核对任务定义并准备好本轮资源清单后执行
.local/all/bin/python benchmarks/osworld/prepare.py --asset-list .local/osworld/required-assets.json
# 使用已核对依赖的评测环境
.local/all/bin/python benchmarks/osworld/agent.py --mode direct --log runs/osworld-mac.jsonl -- \
  .local/osworld/upstream/.venv/bin/python benchmarks/osworld/host.py --capture display --out runs/osworld-mac --environment m4-orbstack-tcg
```

## 复现同预算决策对照

复现下文的旧版混合组时，加 `--model efficientstream-mlx`。两轮从相同的初始系统盘启动，分别用 `--mode planner` 和 `--mode hybrid`。两轮均设置 `--max-calls 6`，使用同一份配置文件。复现首次配对时设 `wait_heartbeat_s = 0`。指定相同的任务、环境名、网站、采集方式和主机预算，每轮独立启动来宾并完成评分。

将两组的 agent 日志分别保存为 `runs/pair/planner/agent.jsonl`、`runs/pair/hybrid/agent.jsonl`。各自传给 host 的 `--out` 指向同目录下的 `score`。以下命令汇总结果，排除原始图片、任务文字、输入内容和坐标。

```bash
uv run python -m benchmarks.osworld.decision_pair runs/pair --task 052
```

做三组对照时，在 `runs/pair/efficient` 保存同一预算下的 `--mode hybrid --model efficientstream-mlx --max-pixels 921600` 结果。保留 `runs/pair/hybrid` 给默认的 MiniCPM 组，`runs/pair/planner` 给 Terra 单独决策组。三组共用同一任务文件和底盘，各自创建独立来宾，逐组执行。下面的命令会核对任务、环境、预算、权限和决策配置。

```bash
uv run python -m benchmarks.osworld.decision_pair runs/pair --task 052 --control runs/pair/efficient
```

报告里的 `unsampled_frames` 表示观察器按采样节奏跳过的来宾帧数，`dropped` 表示队列积压时丢弃的帧数。`reports_sent` 按实际发送次数统计每次决策附带的文字，其中 `spontaneous` 来自本地观察事件，`prompted` 来自决策前的缓存追问。

### 复核等待原因

默认日志按调用记录画面时间、回复时的帧号、观察文字的来源和年龄，以及请求前后的画面差异。设置 `wait_heartbeat_s = 10` 后，模型主动等待时会额外记录唤醒原因和等待毫秒数。若没有剩余调用就直接结束。

如需在本机逐张核对，可在 agent 参数中加 `--review-dir .local/osworld/reviews/052-hybrid`，放在分隔符 `--` 之前。每轮使用新目录。每个任务代次下的 `001.png` 是第 1 次决策实际收到的画面，`001-source-0.png` 对应第 1 条观察文字的源帧。`001.json` 保存两者的帧号、时间、观察文字、动作种类和简短可见依据。源帧不在最近 20 帧内时不保存该图。决策返回时如有新帧，另存为 `001-reply.png`，单击坐标按千分制记录在本机复核文件中。指定该选项会在本机留下原始画面和文字，复核文件夹权限为 0700。不要把这些文件发布到仓库。

在本机使用 `uv run --extra mlx python -m benchmarks.osworld.probe_review .local/osworld/reviews/052-hybrid/1` 对照三种追问方式。每个片段由观察源帧和决策帧组成。输出 `probe-replay.jsonl` 留在私有目录。回放复用同一片段的缓存，只调用本地模型。

配对报告只读取常规日志和评分文件。`timeline` 中的 `changed_during_call` 比较请求帧和回复到达时的最新帧。`resume.reason` 为 `changed` 时，画面已变化。为 `heartbeat` 时，达到等待上限。被守卫拦截后发给主机的 WAIT 由 `blocked` 另行统计。

## 数据权限与题单

[本机清单](macos-inventory.json) · [版本和摘要](source.json) · [六题](streaming.json) · [全量 108 题](all.json)

| 官方分组 | 题号 | 当前进度 |
|---|---|---|
| 同时属于[离线分组](https://github.com/xlang-ai/OSWorld-V2/blob/osworld-v2.1/evaluation_examples/test_v2_offline_no_internet.json) | 047、048、052、068、101 | 052 已完成对照，068、101 已有流式结果。047、048 等待 ZIP |
| 其余流式任务 | 033 | 单独核对网络和站点要求 |

2026-12-17 在 Apple Silicon Mac 上完成了两个 Hugging Face 仓库的网页授权，六份题目代码全部通过 2.1 清单的 SHA-256 校验。[素材清单](streaming-assets.json)记录普通文件的 Git blob ID 和大文件的 SHA-256。主机按所选题目核验文件。052 只依赖官方 TravelHub 站点。

### 052 实测

[EfficientStream 结果](052-stream.json)由官方评分器给出 0 分。主机在 68.02 秒内采集 271 帧。模型逐帧编码 228 帧，没有复用。队列满时丢弃了 20 个双帧片段。114 次回复中，113 次未通过动作解析，最后一次为 `DONE`。没有点击、滚动或输入。实测时 Chrome 右上角显示了恢复标签页的提示。

[Qwen3.5-0.8B 单帧结果](052-frame.json)也是 0 分。[两组配对](052-paired.json)使用相同任务摘要、系统盘、输入权限、分辨率和时间预算。Chrome 这轮加载超出初始化等待时间，开始计时后曾显示白屏，第 37 秒确认首页已显示。Qwen 的第一次点击在第 9.77 秒发出，第 38.69 秒返回。其余 29 次点击集中在 (192, 412) 和 (192, 413)。最后一次在第 898.57 秒发出，控制器返回时已到第 904.58 秒，按 900 秒预算记超时。

| 052 | 采集帧 | 实际编码帧 | 队列丢帧 | 主机收到的回复 | 格式无效 | 执行动作 | 评分 |
|---|---:|---:|---:|---:|---:|---|---:|
| EfficientStream | 271 | 228 | 40 | 114 | 113 | 1 次 DONE | 0 |
| Qwen3.5 | 3603 | 1345 | 908 | 1336 | 962 | 30 次点击 | 0 |

单帧组每片只编码末帧。采集结束时仍在队列中的帧和回复不计入主机已处理的回复。两组复用帧数均为 0。

[本地站点转发](local_site.py)通过容器和来宾系统的回环地址连接 Mac 的网站服务。[运行时准备脚本](local_runtime.py)复制上游 desktop_env，推迟与这组任务无关的导入。站点版本来自官方 [OSWorld-web](https://github.com/Task-Web/OSWorld-web/tree/60c89fe6a8ed934668619d8d26132848239eb8ee) 的子模块。052 使用 TravelHub，068 使用 DinoGame，101 使用 GLB Viewer。

以下命令使用已准备好的项目环境、运行时副本和监听在 18521 端口的 TravelHub 服务。每次执行都要指定新的日志文件和输出目录。

```bash
PYTHONPATH=.:src .local/all/bin/python -m benchmarks.osworld.agent \
  --mode direct --model efficientstream-mlx --max-pixels 921600 --log runs/052-stream.jsonl -- \
  .local/all/bin/python -m benchmarks.osworld.host --task 052 --capture display \
  --runtime .local/osworld/runtime --local-site-port 18521 \
  --environment mac-orbstack-tcg-local --out runs/052-stream
```

### 068 实测

[EfficientStream 结果](068-stream.json)为 0 分。主机采集了 56 帧，编码 46 帧，队列丢弃 8 帧，没有复用。模型等待 20 次，另有 2 次回复以流式标签开头，动作解析器将其拒绝。第 14.19 秒模型提交 DONE，全程没有操作游戏。

### 101 实测

[EfficientStream 结果](101-stream.json)为 0 分。首次启动时 Chrome 和 LibreOffice 同时加载，控制器连接超时。重连后延长了 Chrome 的初始化等待，作答仍限 900 秒。开场及约 20 秒的截图均显示 GLB Viewer 正在初始化。模型在第 18.33 秒已提交 DONE，未填写表格。本轮没有确认三维物体已呈现。

其余 30 次回复中，16 次是动作协议以外的空操作，12 次的动作名大小写不符合协议，2 次无法识别。主机保留分类，没有把这些回复改写为操作。

## 备选方案 · 移植到原生桌面

[2.1 发布清单](https://github.com/xlang-ai/OSWorld-V2/blob/osworld-v2.1/benchmark_releases/osworld-v2.1.json)提供 Ubuntu 的 AWS AMI 和 Docker 路径使用的 x86 QCOW2 虚拟机磁盘。[上游平台指南](https://github.com/xlang-ai/OSWorld-V2/blob/osworld-v2.1/docs/PUBLIC_EVALUATION_GUIDELINE_v2.1.md)把控制端和被操作的桌面分开。Mac 可运行控制程序，原生桌面还需要替换任务初始化、输入和状态读取。若改走原生移植，结果记为 **OSWorld 2.1 macOS 原生移植版**，按题报告覆盖率，和 Ubuntu 成绩分开。

### 获取六份定义

在 Hugging Face 登录后分别申请[任务库](https://huggingface.co/datasets/xlangai/osworld_v2_tasks)和[完整资源库](https://huggingface.co/datasets/xlangai/osworld_v2_assets_gated)。在运行评测的 Mac 上使用 `hf auth login` 登录。项目已有固定版本源码时直接运行以下命令。

```bash
.local/all/bin/python benchmarks/osworld/macos.py --check-access
.local/all/bin/python benchmarks/osworld/macos.py --fetch-tasks
```

[原生检查工具](macos.py)默认读本地文件。第二条按发布版本下载缺失的六份任务定义，校验 SHA-256 后解析 Python 语法树，列出初始化、评分、控制器调用和 Linux 依赖线索。工具不会导入或执行任务代码，也不会下载镜像。若缺少上游代码，先将 [2.1 源码](https://github.com/xlang-ai/OSWorld-V2/tree/osworld-v2.1)放在 `.local/osworld/upstream`。

### 无虚拟机执行方案

1. **逐题确认等价条件。** 按[官方任务接口](https://github.com/xlang-ai/OSWorld-V2/blob/osworld-v2.1/evaluation_examples/task_class/README_v2.1.md)核对原始指令、应用、素材、初始化、评分对象和超时条件。先选能在 Mac 上还原初态且能核验相同产物的一题。依赖 Linux 专用应用、窗口管理器或系统服务且无等价接口时，逐题记录阻塞原因。
2. **重建初态。** 使用专用 macOS 标准用户和每题独立的工作目录。浏览器任务使用空白用户配置和固定版本站点，文件任务从校验过的素材副本启动。每次运行前核对输入文件和应用状态，运行后清理该次副本。
3. **保持连续观察。** 用 ScreenCaptureKit 捕获指定应用窗口，记录窗口身份、缩放、原始时间戳和丢帧。对照组共用屏幕大小、采样节奏、指令、动作权限和预算。MiniCPM 和 EfficientStream 保留跨片缓存，Qwen 每片只读最后一帧。切换任务清空状态。视觉组只向模型提供画面和指令。
4. **执行与评分隔离。** 原生输入层把预测坐标转换为窗口内点，操作前确认窗口和焦点。评分进程读取任务产物或服务端状态，复用可移植的原评分函数。需要替换 Linux 状态读取时，先用已知成功和失败产物核对评分一致性。模型输出 DONE 只触发评分。
5. **报告结果。** 记录原始得分、完成率、任务总耗时和误操作。能独立标记变化时刻与正确动作的题再统计变化到动作的 P50/P95。超时计失败，缺少移植或环境异常单列。每次列出已运行题号和覆盖分母。
