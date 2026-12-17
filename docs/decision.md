# 视觉决策层

[项目配置](../helljumper.toml)选择 GPT‑6.1 Terra。OSWorld 入口和 Mac 单窗口助手共用[规划器](../src/helljumper/harness/decision.py)及[控制循环](../src/helljumper/harness/control.py)。已有的 watch、回放和报价单基准仍使用原来的本地路径。

| 模式 | 视觉输入 | 决策 | 适用入口 |
|---|---|---|---|
| hybrid | 最新完整画面和 EfficientStream‑0.8B 最近四秒的事件 | 配置的视觉模型 | OSWorld、Mac 助手 |
| planner | 最新完整画面 | 同一视觉模型，不加载本地观察模型 | OSWorld、Mac 助手 |
| direct | 本地帧流 | 直接使用本地模型的输出 | OSWorld 原始对照 |

## 模型与调用

```toml
[decision]
mode = "hybrid"
provider = "codex"
codex_transport = "stdio"
model = "gpt-6.1-terra"
timeout_s = 60
interval_s = 1.0
wait_heartbeat_s = 10
max_calls = 16
```

- 通过 `--config` 指定配置文件。`--mode`、`--decision-provider`、`--decision-model` 和 `--max-calls` 覆盖对应配置。OSWorld 的 `--model` 仅选择本地后端。
- `codex` 使用现有登录。默认的 `stdio` 通过 [Codex App Server](https://developers.openai.com/codex/app-server/) 在整个运行期间复用一个进程。每次决策创建独立的临时会话，完成后取消订阅。可切换为 `codex_transport = "exec"`，每次通过 [Codex 非交互命令](https://developers.openai.com/codex/noninteractive) 启动新进程。优先选择 ChatGPT 桌面版自带的 Codex，再查找 PATH。可在配置中用 `codex_bin` 明确指定可执行文件。每次单独发起只读、临时、无网页搜索和 shell 的请求，使用 JSON Schema 约束动作。版本或权限不支持时报告错误，不切换模型。
- `openai` 使用 [Responses API](https://developers.openai.com/api/docs/quickstart)，从进程环境读取 `OPENAI_API_KEY`，请求设置 `store=false`。两种方式都要求所选模型支持图片理解和结构化输出。
- 每个任务最多调用 `max_calls` 次，完成复核也占一次。每轮只保留一个在途请求，避免连续帧触发并行计费。Codex 进程启动和上下文开销计入延迟。

**发送范围**　hybrid 和 planner 会把任务文字、选定的窗口或来宾桌面图片、最近动作及状态送到所选服务。hybrid 还会发送近期观察摘要、最新观察的帧号、事件类型和延迟、上次页面刷新时间及两次规划之间的丢帧数。即使没有文字观察，规划器仍可看图。图片和动作历史可能包含敏感信息。stdio 通过进程管道传图。exec 在临时目录生成一张 PNG 和结构化结果，调用退出时清理。决策日志记录动作种类、来源帧、观察统计、耗时、拒绝类别和服务返回的 token 用量。语音仅在指定语音模型后采集，本地转写的最终指令会进入模型请求。

## 观察器静默时如何处理

流式模型每次原始输出保留在事件统计中。连续四秒没有可用文字，或者切换页面后旧事件已清空时，在下一次规划前询问本地模型当前界面可见的内容。追问使用 [stream_question](../src/helljumper/models/efficientstream_mlx.py) 复制当前视频上下文，在独立缓存中解码至多 28 个 token，不重复编码截图。超过 2.5 秒、早于当前页面或来自已取消指令的结果直接丢弃。

规划器接收的文字标明来源。`spontaneous` 表示主动报告，`prompted` 表示追问回答。追问的接受计数代表文本通过时间和非空检查，内容准确度需要对照画面评估。完成复核只看最新截图和任务目标。

## Mac 单窗口

先列出窗口，再把下例的 123 换成目标窗口 ID。从项目根目录运行。

```bash
.local/all/bin/helljumper windows
.local/all/bin/helljumper assist --window 123 --instruction '打开供应商 C 的报价'
```

默认仅显示建议。加 `--execute` 后才会操作。点击需要对应唯一可按下的 AX 控件，输入需要可编辑、非安全的焦点控件。仅允许翻页、Tab、Shift+Tab、Esc 和查找等已实现的导航操作。切换焦点、窗口移动或目标不明确会阻止操作。Ctrl+C 终止会话。

使用已有的 whisper.cpp 和本地权重时，可加 `--voice-model /path/to/ggml-model.bin --language zh`。本机需要 `whisper-cli` 和 Python 的 sounddevice。麦克风输入为 16 kHz 单声道 PCM，按 40 ms 分块。检测到说话时取消待决请求，讲话期间增量转写，静音约 560 ms 后提交最终转写，识别到停止或取消时退出。已派发给系统的操作无法撤回。OSWorld 评测不启用麦克风或人工改口。

## OSWorld 052 实跑

[首轮记录](../benchmarks/osworld/052-hybrid.json)使用 Codex 和 GPT‑6.1 Terra，以 `--max-calls 6` 覆盖默认 16 次。Mac 本次使用 `HELLJUMPER_MEMORY_POLICY=pressure`，只在 macOS 报告正常内存压力时允许推理。未设置该变量时还会检查可用内存余量。

| 层次 | 实测 |
|---|---|
| 来宾画面 | 1920×1080，共 681 帧 |
| 本地观察 | 1280×704，编码 538 帧，复用 0 帧，积压丢弃 140 帧，结束时还有 3 帧没有结果 |
| 流式状态 | 269 次更新均静默，268 次沿用之前的缓存，4 次页面刷新，跨过 35 次短暂积压 |
| 决策 | 6 次均使用最新原图，文字观察数均为 0。单次耗时 14.56 至 54.50 秒 |
| 执行 | 等待 1 次，点击 5 次中 3 次因画面变化被拦截，执行 2 次 |
| 评分 | 170.84 秒达到 6 次调用上限，得分 0。主机将预算耗尽归入 timeout，具体原因记录为 decision_limit |

### 同预算对照

[两组原始统计](../benchmarks/osworld/052-terra-paired.json)来自版本 `d3d5abb`，两组均通过 stdio 调用同一型号的 Terra。独立启动两台来宾，使用同一系统盘，先后执行任务。任务摘要、环境、动作权限和预算的配对检查通过。

| 测量项 | planner | hybrid |
|---|---:|---:|
| 采集帧 | 252 | 214 |
| Terra 调用次数 | 6 | 6 |
| 含有 0.8B 文字的调用 | 0 | 6 |
| 单次 Terra 调用中位数 | 6.799 秒 | 5.817 秒 |
| 总 token | 53,179 | 53,517 |
| 任务耗时 | 63.33 秒 | 53.77 秒 |
| 实际执行 | 1 次点击 | 0 次 |
| 得分 | 0 | 0 |

planner 先等待 3 次，再提出 2 次点击和 1 次输入。画面变化拦下 1 次点击和 1 次输入。hybrid 的 85 次流式更新全部静默，编码 170 帧、积压丢帧 40、结束时 4 帧未返回，页面刷新计数为 0。6 次追问均收到可用时限内的非空文字，追问各耗时 323 至 879 毫秒，Terra 仍全部选择等待。两轮都因调用用尽结束。现有记录无法区分页面加载进度和观察文字对决策的影响。

首轮使用 exec 的 6 次调用中位数为 16.383 秒。新旧运行的画面、动作和请求内容均有差异，无法单独量出复用进程带来的提速。

## 等待页面变化

当规划器主动返回 WAIT 时，先等最短调用间隔，再把最新画面与它刚看到的原图比较。页面已变化就继续，否则只在本地观察。160×90 预览中，至少 1% 像素变化，或一个 10×10 区域中至少 40% 像素变化，会唤醒规划器。单通道差值至少 32 才计为变化。默认最多再等 10 秒，避免漏掉细小的文字变化。若动作已因目标改变被拦截，直接在新画面重规划。

`wait_heartbeat_s = 0` 关闭等待逻辑，复现本轮配对时的固定间隔。追问和这段等待都不会额外消耗 Terra 调用次数。

## 动作和完成检查

本地模型持续处理视频，视觉规划器只在需要决策时取新图。动作返回后，先比较原图与当前画面，点击和拖拽还需检查目标附近。已变化的目标会被拒绝。主机继续执行原有的帧年龄、动作语法和命中区域检查。收到动作回执后才开始下一轮，画面未变化时阻止重复动作。

规划器要求结束时，在新画面上另起请求，只给目标与当前画面，省略先前的判断和理由。两次都返回有证据的 DONE 才允许提交。最终评分仍由 OSWorld 任务代码决定。

混合模式下，短时积压只丢弃排队帧，记录 gap 和 bridged_gap_ms。任务、窗口、尺寸或缩放改变、明确报告断流，或保留帧间隔超过 1.5 秒时仍清空本地上下文。旧的 direct 对照保留原有重置策略。
