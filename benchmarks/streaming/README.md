# 0.8B 视频对照

[事件回放](../events.py) · [输入核对与汇总](../compare_events.py) · [实机窗口动作](../vision/README.md)

## 事件识别

使用同一批 640×360 合成报价页，覆盖加载完成、重试、保持加载、400 ms 瞬时提示、重试后加载成功、重复报错、切换窗口和长静默。总计 49 秒，490 个输入帧，10 次 READY 或 RETRY。窗口切换使用新窗口 ID 和另一套行序。每个场景重置会话，历史检索关闭。

每 200 ms 封片。EfficientStream 连续编码两帧，Qwen3.5 每片重建缓存读取最后一帧。两者使用同一状态指令，均关闭视觉特征复用。按时间戳、窗口 ID 和帧像素生成 SHA-256，逐场景核对输入和事件真值。

解析器读取 WAIT、READY、RETRY。重复状态合并，WAIT 结束当前状态。画面时间和报告到达时间都在目标状态持续期间、且标签正确，计一次命中。误报、漏报分别记为 FP、FN。命中延迟从状态开始算到报告到达。更新耗时单独统计。

| 后端 | 命中 | 误报 | 漏报 | F1 | 命中延迟 P95 | 更新 P95 | 丢片 |
|---|---:|---:|---:|---:|---:|---:|---:|
| [EfficientStream BF16](es-16.json) | 2 | 3 | 8 | 0.267 | 397.7 ms | 176.5 ms | 0 |
| [EfficientStream INT8](es-8.json) | 2 | 3 | 8 | 0.267 | 391.0 ms | 175.2 ms | 0 |
| [EfficientStream INT4](es-4.json) | 2 | 0 | 8 | 0.333 | 396.8 ms | 177.8 ms | 0 |
| [Qwen3.5 BF16 单帧](qwen-frame.json) | 0 | 8 | 10 | 0.000 | — | 160.2 ms | 0 |

[逐场景对照](summary.json)确认四组输入摘要和消费时间戳一致。Qwen3.5 的 245 次回答全是 READY，每个场景首次出现时算一次误报。持续重复同一状态不会再次触发。按[输入核对脚本](../../research/qwen_inputs.py)对比模型随附对话模板、Transformers 图像预处理和 mlx-vlm 位置编码，三种页面的投影前输入各不相同，[对比结果](qwen-inputs.json)一致。

三种精度各编码 490 帧，异常重置均为 0。INT4 减少了 3 次误报，三者均漏掉 8 次变化。事件 F1 目标为 0.90。

把 BF16 片长从 200 ms 改到 [1000 ms](es-16-1000.json)，保持输入和采样率相同。命中从 2 次增加到 3 次，误报从 3 次增加到 10 次，F1 从 0.267 降至 0.261，命中延迟 P95 从 397.7 ms 增至 1577.7 ms。

[原计划 CLI 对照](compare.jsonl)另用 5 秒报价单，两端各更新 25 次，均未丢片。单帧编码 25 帧，流式编码 50 帧。更新 P95 分别为 188.4 和 167.8 ms。

## 中文文字与控件

[原始 54 组输出](readability.jsonl)来自[高分辨率渲染脚本](../readability.py)。每组在同一会话连续输入“加载中”和“已加载”两个片段。分别阅读状态文字并定位供应商 B 对应的同名按钮或小复选框。CER 按两个状态共 6 个汉字的编辑距离计算，控件按预测点是否落框评分。

三档画面为 1920×1080、2880×1800 和 3840×2160，字号为 12、16、20 像素。每档画面与字号各测两种控件，形成每种处理方式下的 18 组。

| 处理方式 | 状态文字 CER | 两次状态均正确 | 按钮点命中 | 复选框点命中 |
|---|---:|---:|---:|---:|
| 230400 像素 | 100% | 0/18 | 0/9 | 0/9 |
| 921600 像素 | 100% | 0/18 | 0/9 | 0/9 |
| 锐化后缩至 921600 像素 | 100% | 0/18 | 0/9 | 0/9 |

## 复现

在安装了 mlx extra 和两套权重的环境中，从项目根目录执行。

```bash
for bits in 16 8 4; do
  python benchmarks/events.py runs/events/es-$bits.json --bits "$bits"
done
python benchmarks/events.py runs/events/qwen-frame.json --backend qwen-frame
python benchmarks/compare_events.py runs/events/es-16.json runs/events/es-8.json runs/events/es-4.json runs/events/qwen-frame.json
python benchmarks/events.py runs/events/es-16-1000.json --chunk-ms 1000
python benchmarks/readability.py runs/events/readability.jsonl
```
