# 架构与实现

> 下文包含历史设计。EfficientStream 现使用 `text_anchor_pair_compare_commit_v3`，MiniCPM 保留 v2；旧像素差刷新说明不能用于验收新实现。详见 [EfficientStream 当前实现与真实验证](efficientstream-repair-2026-12-18.md) 和 [原迁移审计](audit-2026-12-18.md)。

## 采集与时钟

每帧包含从输入起点计算的毫秒 PTS、源帧编号、窗口、坐标比例与 RGB 像素。定时回放使用事件循环的单调时钟。PyAV 增量解码本地视频，遇到无时间戳的帧明确失败。采样取各时间槽的第一帧，片长与 FPS 分开配置。末片用帧的显示时长判断完整性。跳过采样槽、倒退、几何变化或缓冲溢出都会结束旧时间段。静止画面仍可进入后端。若采集端完全停止送帧，需等待新帧或退出才能封口。

ScreenCaptureKit 回调仅向容量 3 的队列提交 CVPixelBuffer 引用与时间信息，消费者在锁定期间按实际行跨度从 BGRA 解包到独立 RGB 图像，然后释放引用。主屏采集排除当前进程的窗口，最长宽度 1280 像素。MLX 路径另外经过缩放、NumPy 重排以及张量构建。

每个会话一个推理线程。异步 append 将片段交给有界队列。积压超过容量会逐片记录 gap，清掉未处理的积压。默认在下个片段重置。[混合模式](decision.md)在同一任务、窗口和几何条件下保留间隔至多 1.5 秒的上下文，明确的断流仍触发重置。更换指令立即设置旧停止信号并更换 generation，晚到的响应在发送和消费时都受到检查。正常 close 排空队列，取消则先清空未执行项。报价单执行器在测试应用内部调用控件，校验 generation、窗口、版本、按钮可用性、归一化坐标和证据年龄，按命令和意图去重。取消会清空待发送动作。

## 模型与上游

权重清单在 [manifest.json](../src/helljumper/models/manifest.json)。每项包含固定 revision、模型卡声明的许可证、字节数和校验值。64 位十六进制是文件 SHA-256，40 位是 Git blob ID。权重不入库。EfficientStream-0.8B 标为 MIT，Qwen3.5-0.8B 标为 Apache-2.0。[MiniCPM-o 4.5 MLX 4bit](minicpm-plan.md) 为 Apache-2.0 社区量化版，现为默认观察模型。

### MiniCPM-o 视频观察

[MLX 适配器](../src/helljumper/models/minicpm_mlx.py)从本地 safetensors 加载语言、视觉和重采样权重。每个采样帧分别编码为 64 个视觉 token，连同时间戳写入同一份 KV 缓存。默认窗口为 8 秒，到期按完整帧移除，保留系统指令和任务。采样帧不做哈希复用。首帧和画面变化触发文字报告，报告和追问在临时缓存中解码，避免把旧回复写回视频历史。语音输入仍由可选的 whisper.cpp 处理。

### EfficientStream 对照

[上游提交](https://github.com/ahmedheakl/EfficientStream/tree/29736383d1c05a292bd195869e10ec7159b28810) 的读取器、循环、模型、提示词、KV 和依赖文件按 SHA-256 固定。对已检出的快照执行以下两条命令可重做读取器对照。

```bash
uv run python fixtures/quote/render.py runs/quote.mp4
uv run python research/reader.py /path/to/EfficientStream runs/quote.mp4
```

上游 small 环境指定 CUDA 12.8、torch 2.8.0、transformers 5.14.1 和专用注意力、卷积算子，旧版循环状态重置问题见其 [依赖说明](https://github.com/ahmedheakl/EfficientStream/blob/29736383d1c05a292bd195869e10ec7159b28810/requirements/small.txt)。与本仓库 uv 环境隔离。

| 项目 | 上游参考 | 本地实验 |
|---|---|---|
| 时序 | 默认 4 FPS，每秒更新 | 每对帧取真实 PTS 均值，奇数尾帧复制，范围标签使用实际片段起止 |
| 图像 | torchvision，常规像素上限 230400，最新一秒另走原分辨率 | Pillow 双三次缩放，按像素预算缩放，16 px patch，2×2 合并 |
| 模型 | Transformers GPU，原始提示词及重复回滚 | mlx-vlm Qwen3.5，原始 BF16 权重，自定义观察指令，贪心最多 64 token |
| 状态 | 循环状态持续，注意力裁剪后重新旋转剩余键，有历史检索 | 只永久保留文本锚点；包括首轮在内的视觉 attention 按窗口淘汰，循环状态大小有界。模型确认变化后恢复文本锚点的 6 层 KV 和 18 层循环状态，再提交新页面 |
| 当前状态追问 | 新缓存，支持近期视觉特征及历史检索 | 复制当前 24 层流式状态，从最新位置追加文字问题。只有显式传入独立截图时才做单帧问答 |
| 单帧 | 独立对照 | qwen-frame 每片仅编码末帧，下一片新建全部缓存 |

单机重复检查逐步比对解码哈希、帧号、token 数、位置与缓存长度，并从每层的循环状态和注意力 KV 抽样。

### EfficientStream 页面切换

[流式引擎](../src/helljumper/models/efficientstream_mlx.py)在首帧进入模型前保存系统与任务指令对应的纯文本缓存。新一片先编码一次；实际模型在隔离的“文本锚点 + 前一片特征 + 当前片特征”上回答比较问题，既不引入旧描述，也不重复编码上一片。完全相同的画面可跳过比较；像素差不直接决定语义变化。

模型确认变化后恢复文本锚点对应的 24 层状态，再写入当前片已有的特征并生成提交页观察。比较文本和旧候选回复不会注入新页。未知比较答案明确报错，`page_refresh` 仅表示真实模型确认后实际提交的缓存刷新，不是任务成功。缓存追问复制当前状态，只追加文字。

旧 Chromium 研究驱动及其结果为历史材料。本次使用 Codex 内置浏览器采集受控的固定版本 TravelHub 页面，再由[真实模型回放入口](../benchmarks/osworld/replay_observer.py)记录比较、提交和追问的状态摘要；不构成官方 Ubuntu 任务执行。

## 隐私与贡献

Watch 不请求辅助功能或麦克风权限。doctor 被动查询屏幕录制与辅助功能状态。Watch 和原有回放使用本地推理。OSWorld 与 assist 的 hybrid 和 planner 模式会调用云端决策模型，发送范围见[决策层说明](decision.md)。普通追踪日志不保存原始画面、音频、控件正文或命令正文；受控评测可显式启用本地 `--record-model-text` 和 `--review-dir`。请勿提交私人或工作桌面截图、缓存、权重、令牌或可识别个人的日志；公开受控测试页面的截图须保留来源与输入摘要。

提交前在 Python 3.12 下执行 `uv run pytest -q` 和 `uv run ruff check .`。新增平台适配应延迟加载。遇到失败请保留最小合成输入、种子、后端、版本和失败计数。性能报告列出供电、热状态、分辨率、后台负载与采样时长，区分实时和离线。按机器内存容量分组报告。

## 统一内存保护

日志字段 `peak_nonfree_including_cache_percent`（旧名 `peak_percent`）记录含文件缓存的非空闲页占比。程序用空闲页和推测页计算原始空闲量，另记文件支持页和系统内存压力等级。

当前推理要求实际系统内存压力为正常等级，并由 `memory_pressure -Q` 的系统可用量估计保留物理内存的 5% 加 1 GiB，加载前再预留 4 GiB。原始空闲页仍记录，但不再把它误当作全部可用量。测量不可用或真实压力升高均停止推理，不使用 pressure-only 捷径绕开容量约束。旧网页实验的特定预算与采样等待不代表当前默认配置。
