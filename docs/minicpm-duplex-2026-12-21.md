# MiniCPM-o 4.5 官方全双工接口实测

[评估计划](minicpm-plan.md) · [逐单元原始记录与权重校验](../benchmarks/integration/minicpm-duplex-2026-12-21.json) · [模型适配](../src/helljumper/models/minicpm_duplex.py) · [视频入口](../src/helljumper/streaming/duplex.py)

## 实时窗口入口

窗口入口为 `.local/duplex/bin/helljumper duplex --window "$WINDOW_ID" --fps 2 --seconds 30`，使用 ScreenCaptureKit 采集指定窗口，当前仅输入视频。本机只识别到一台显示器，未在主屏打开测试窗口。窗口实测、麦克风实时对话、语音合成输出、打断和桌面操作均未验收。原生 `assist` 仍使用 EfficientStream 和 Terra。

[采集器](../src/helljumper/platforms/macos/capture.py)将系统提供的像素缓冲区转换为带时间戳的内存帧。[窗口分支](../src/helljumper/streaming/duplex.py)将同一秒内选中的帧交给本机模型，直接更新同一会话。无需编码为视频文件，也没有向远程服务发送屏幕的步骤。标准输出含文本与时间信息，重定向时会留下文字记录。下方 MKV 和 WAV 属于单独的离线复测环节。

## 离线回放结果

M4 Pro，64 GB。两段均为约 8 秒的历史录像。列出的处理时间包括解码、内存检查和推理，加载时间另列。没有按墙钟节奏播放。

| 输入 | 送入模型 / 源帧 | 冷启动 | 处理 | 完整回答 |
|---|---:|---:|---:|---|
| London B 全帧 + 语音 | 26/26 | 10.32 s | 36.52 s | The city is London. |
| Tokyo B 全帧 + 语音 | 26/26 | 10.33 s | 37.34 s | The city is Tokyo. |
| London B 每秒 2 帧 + 末尾文字追问 | 16/26 | 11.35 s | 23.56 s | 继续监听，无回答 |

全帧模式下每秒实际输入依次为 4、3、3、3、3、4、3、3 帧。两次均先监听三个单元，第 4 和第 5 单元边接收画面边输出词段，London 在第 5 单元完成回答，Tokyo 在第 6 单元完成，之后都恢复监听。两段缓存从 19 分别增至 1,847 和 1,848 个位置。纯视频回放后再发送相同的文字问题，视觉提交号仍为 8，新增图像编码为 0，返回监听。语音输入和文字追问的时机及帧数不同，不能单独归因于提问方式。

首次 SDPA 全帧试验中，London 在完成首轮回答后、Tokyo 在首轮结束前连续输出 token 0（感叹号），两段均有未完成的轮次。Tokyo 的半句未计作有效回答。保留在记录的 `previous_sdpa_runs` 中。改用 eager attention，增加预填 logits 有限性检查并校验生成的听说标记后，使用同一批文件反序复测得到上表结果。首次失败时未采集 logits，尚未证实根因。另两次早期 SDPA 采样回放分别向模型提交 London 8/26、Tokyo 16/26 帧，都完整回答了城市名。

这两段只验证了多帧全双工输入和分段输出。处理速度明显落后于原录像，尚不能支持实时操作。两个已有样本不能证明新页面准确率、弹窗核验能力或整段任务成功率。

## 接入范围

`helljumper duplex` 是独立只读命令。按 [OpenBMB 的 Duplex Omni 接口](https://huggingface.co/openbmb/MiniCPM-o-4_5#duplex-omni-mode)，每次启动创建一个 `as_duplex()` 会话。只在开头调用 `prepare()` 写入文字指令。后续交替调用 `streaming_prefill(frame_list=…, audio_waveform=…)` 和 `streaming_generate()`。模型在同一个 KV 缓存中逐单元选择继续听或输出，发言期间仍接收新视频。使用 greedy 解码，启用官方 basic 滑窗。短片没有触发长历史淘汰。

[官方实现](https://huggingface.co/openbmb/MiniCPM-o-4_5/blob/fb09628e98b1f55d8d5b863e0eccfcdd11bff499/modeling_minicpmo.py#L2777)每秒处理一个单元，`frame_list` 可以有多帧。`--all-frames` 按原时间戳把同一秒内所有视频帧一起交给模型。`--fps N` 每秒分 N 个时间段，每段取首帧，默认 N 为 1。前者只用于本地文件，输入帧率越高，每批的资源需求越大。离线回放允许推理慢于视频，由队列反压解码器。窗口模式在积压超过四个待处理单元或采集不连续时明确报错。

`is_listen` 表示继续听。只有收到 `end_of_turn` 才把各段 `text` 合并成 `response`。每段输出携带帧号、时间戳、会话、代次、视觉提交号、实际写入的视觉和音频特征组数、生成 token、缓存长度与耗时。文本追问单独调用同一会话的 `streaming_prefill(text_list=…)`，沿用上次视觉提交号。监听、半句和未结束的轮次均不能用来授权桌面动作。

## 复现

在 Apple Silicon Mac 使用单独的 Python 3.12 环境。现有 mlx-vlm 环境使用不同版本的 Transformers。运行前按[项目清单](../src/helljumper/models/manifest.json)校验全部模型文件。已有校验通过的本地模型可以跳过 fetch。

```bash
uv venv --python 3.12 .local/duplex
uv pip install --python .local/duplex/bin/python -r requirements-duplex.txt -e '.[macos]'
.local/duplex/bin/python -m helljumper.models.fetch minicpm-o-4_5-mlx-4bit
.local/duplex/bin/python -m research.minicpm_int4_check
export TOKENIZERS_PARALLELISM=false
for city in london tokyo; do
  .local/duplex/bin/helljumper duplex --video "runs/duplex/$city.mkv" \
    --all-frames --audio-wav runs/duplex/question.wav
done
.local/duplex/bin/helljumper duplex --video runs/duplex/london.mkv --fps 2 \
  --question 'What city is in the destination search box on the screen?'
```

两个 MKV 来自本机已有的 TravelHub 录像。London B 取第 78–103 帧，Tokyo B 取第 110–135 帧，每段各 26 帧。核对每张 JPEG 的 SHA-256 后直接封装 MJPEG，时间戳减去首帧时间。录屏来源、逐帧时间及文件摘要见原始记录。本机复测素材在 `runs/duplex/`，不随 Git 分发。其他录像可直接替换路径。

语音问题由 macOS `say` 朗读，与两段视频首帧对齐。问题未给出城市名，模型答案来自实时推理过程。只读独立的 16 kHz 单声道 PCM16 WAV，短于视频的部分补静音。不会自动读取视频内嵌音轨，也不会打开麦克风或播放声音。

```bash
say -o runs/duplex/question.aiff 'What city is in the destination search box on the screen?'
afconvert -f WAVE -d LEI16@16000 -c 1 runs/duplex/question.aiff runs/duplex/question.wav
```

## 权重和运行时

使用 [andrevp 的 MLX 4-bit 权重](https://huggingface.co/andrevp/MiniCPM-o-4_5-MLX-4bit/tree/2f69d71c5aa81cc5ccc2fd1918b921e611c058db)。对照 OpenBMB 固定版本，在适配前逐一核对了 `as_duplex` 和 `MiniCPMODuplex` 的 Python 语法树，两者均一致。两个完整源码文件有差异。发布包的[初始化逻辑](https://huggingface.co/openbmb/MiniCPM-o-4_5/blob/fb09628e98b1f55d8d5b863e0eccfcdd11bff499/modeling_minicpmo.py#L2525)无条件初始化语音合成。加载器在临时副本上给该调用加了 `generate_audio` 条件，关闭语音输出，保留官方预填、缓存、听说决策和生成逻辑。磁盘上的权重与源码保持原样。

推理后端是 PyTorch 2.8 MPS。将语言模型 36 层中的 252 个注意力和前馈投影按 MLX affine 分组重排成 MPS INT4，其他已加载权重使用 BF16。所有权重严格匹配加载。没有新训练或下载另一套模型。这组耗时仅适用于这套适配器。

[转换检查](../research/minicpm_int4_check.py)从每个投影取 128 行、连续四个量化组，用单位矩阵验证 MPS 运算和 MLX 解量化结果。最初暴露了转置后参数不连续的问题。修正后共核对 8,257,536 个值，差异为 0。该检查只覆盖抽样权重，没有验证全部激活或模型准确率。

最初将全部已加载模块展开为 BF16，音视频模式加载后 MPS 已分配 18,128,467,456 字节。多轮 CLI 遇到 macOS 压力等级 2，在推理前或回放途中停止。保留 INT4 投影后同项为 8,159,655,424 字节。这是加载后的分配量，非峰值。两组系统负载也不同。加载预留 16 GiB，保留系统压力等级 1、5% 下限和 1 GiB 安全量，短暂压力升高时最多等 15 秒再检查，持续异常则退出。
