# OSWorld 2.1 · Ubuntu 任务运行说明

当前默认 [hybrid 模式](../../docs/decision.md) 用本地 0.8B 观察、GPT‑6.1 Terra 决策，将来宾画面发送到所选服务。下文复现原始本地对照时显式指定 `--mode direct`。用 `--mode planner` 可单独运行决策模型。

## 运行方式

[host.py](host.py) 每题启动一台新的 [Ubuntu x86 虚拟机](https://github.com/xlang-ai/OSWorld-V2/blob/osworld-v2.1/benchmark_releases/osworld-v2.1.json)，调用上游 `DesktopEnv.reset`、`step` 和 `evaluate`。主机默认从虚拟机的 WebSocket 接收 4 FPS PNG 流，队列保留最新一帧。可用 `--capture poll` 轮询抓屏，通过标准输入输出或 SSH 传输题目和画面。每题默认 900 秒、200 次动作，从发出指令开始计时。

| Mac 入口 | 输入与操作 |
|---|---|
| [window.py](window.py) | 显示实时桌面，转发鼠标、键盘和提交操作。操作员用 `--system` 填写系统名。关闭窗口中断任务。 |
| [agent.py](agent.py) | 原始对照加 `--mode direct`，用 EfficientStream-0.8B 连续观察，每两帧更新一次。传 `--model qwen-frame` 后每次只读最新一帧。换题重置推理状态。 |

模型入口默认将 1920×1080 桌面编码为 1280×704。`--max-pixels` 可选 230400、518400、921600、2073600。

- 鼠标支持单击、双击、右键、拖拽和竖向滚动。拖拽分为移动到起点和拖到终点，共计两步。
- 键盘支持 `PRESS enter`、`HOTKEY ctrl+s`、`TYPE text`。输入文本限 512 个可打印 ASCII 字符，日志记录长度。
- 主机校验题号、帧序和 1.5 秒时限。点击类操作复核目标周围 64×48 区域，拖拽同时复核起点和终点。任一通道差值超过 24 的像素占比超过 2% 时拒绝操作。滚动、键盘和提交跳过图像比较。`actions.jsonl` 逐条记录拒绝原因。
- [compare.py](compare.py) 逐题核对镜像、指令摘要、运行环境、权限、完成条件和预算。入口差异单列在 `different_interfaces`，支持 `direct` 与 `mac-window-*` 配对。

## 准备环境

从项目根目录执行。Apple Silicon 使用 [Mac 端的 Docker 适配](README.md)，以下示例展示独立 Linux 主机的调用方式。评测主机需要本项目的 `benchmarks/osworld` 目录。已有 `.local/osworld/upstream` 源码时跳过克隆。

1. 在 [任务库](https://huggingface.co/datasets/xlangai/osworld_v2_tasks)和[资源库](https://huggingface.co/datasets/xlangai/osworld_v2_assets_gated)分别完成授权。在实际下载主机通过 hf auth login 登录。令牌只在本机输入。
2. 在隔离的 Docker 主机按[官方说明](https://github.com/xlang-ai/OSWorld-V2/tree/osworld-v2.1)准备网络、站点和必要配置。优先用有 KVM 的 Linux 主机。无 KVM 时上游使用软件仿真。评测服务端口只应对隔离网络开放。
3. 先按固定提交获取本轮任务定义。逐题核对实际依赖，复用已安装的软件和系统盘。按[本轮资源清单](README.md)下载所需文件。

```bash
git clone --depth 1 --branch osworld-v2.1 https://github.com/xlang-ai/OSWorld-V2.git .local/osworld/upstream
.local/all/bin/python benchmarks/osworld/prepare.py
```

## 执行与复核

用真实主机名和工作目录代替示例中的 bench-host 和 helljumper。需要在远端环境中配置 WEBSITE_HOST_SUFFIX 等任务所需变量。下方每条命令独立启动一轮，输出目录必须为新目录。

```bash
.local/all/bin/python benchmarks/osworld/window.py --system operator-A --width 1280 -- \
  ssh -T bench-host 'cd helljumper && .local/osworld/upstream/.venv/bin/python benchmarks/osworld/host.py --out runs/window-A --environment lab1'

.local/all/bin/python benchmarks/osworld/agent.py --mode direct --log runs/observer.jsonl -- \
  ssh -T bench-host 'cd helljumper && .local/osworld/upstream/.venv/bin/python benchmarks/osworld/host.py --out runs/direct --environment lab1'
```

窗口对照时另开独立一轮，将 operator-A 和 window-A 分别改为第二端的标签和新目录。每题落盘 actions.jsonl、上游 result.txt 及可用时的 result.json。主机端 run.json 按题写入，含两端比对所需的指令摘要、镜像、权限、预算、采集帧数和计时。score 保留官方原值。completed 使用本项目规则，预算内提交且得分为 1 才算完成。时间或步数耗尽计失败。环境错误或断连记为缺失。六题齐全后汇总完成率、总耗时和共同成功题目的耗时中位数。

```bash
python benchmarks/osworld/compare.py runs/window-A/run.json runs/direct/run.json --suite streaming
```
