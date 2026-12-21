# MiniCPM-o 4.5 MLX 4-bit 的帧率与页面判断

**保留原生执行配置。** 在两段 1 FPS 录屏中，只要求模型回答页面是否变化，减少了等待和队列丢弃，但漏掉一次候选菜单关闭。在 London 2 FPS 的两轮中，程序都丢弃了 26/66 个入队帧。这个实验测到了当前程序的限制，未测出模型的帧率上限。

[评估计划](minicpm-plan.md) · [逐帧记录及实际回答](../benchmarks/integration/minicpm-stages-2026-12-21.json) · [此前 130 秒压力回放](travelhub-minicpm-2026-12-21.md)

## 先区分三个频率

[OpenBMB 原模型卡](https://huggingface.co/openbmb/MiniCPM-o-4_5)说明视频理解可处理最高 10 FPS 的视频，主动交互每秒决定一次是否发言。这两项都没有承诺本机的实时处理速度。[社区 MLX 4-bit 示例](https://huggingface.co/andrevp/MiniCPM-o-4_5-MLX-4bit/blob/2f69d71c5aa81cc5ccc2fd1918b921e611c058db/streaming.py#L533)将屏幕采集设为每秒一帧，并与音频块对齐。Helljumper 的 [MiniCPM 采样器](../src/helljumper/streaming/backend.py#L89)也设置为每秒选一帧。项目使用自己的纯视觉缓存和查询流程，未运行音频或语音合成。

## 实时回放

64 GB M4 Pro，MLX 0.32.4，mlx-vlm 0.8.5。每轮独立加载本地 `andrevp/MiniCPM-o-4_5-MLX-4bit`，校验固定版本 `2f69d71c5aa81cc5ccc2fd1918b921e611c058db`。London B 为 103 帧、33.295 秒，Tokyo B 为 135 帧、42.713 秒。每个采样时间段取第一帧立即入队，编码尺寸 630 × 350，保留 8 秒历史，队列容量两帧。满时程序清除等待帧并重建视觉上下文。两段录像分别按原始接收时间播放一遍，不对较慢的执行组暂停视频。

“原问题”要求先答 YES 或 NO 再解释变化。“简答”只要求 YES 或 NO。仅改刷新前比较的输出要求。两组都需要真实模型判断变化，刷新后再生成状态报告。后续追问从已提交缓存读取。所有有效追问均检查代次、帧号、时间戳、提交号及额外视觉调用数。超时的追问计入总数。

| 录屏和采样 | 比较要求 | 采样跳过 | 入队 | 编码 | 队列丢弃 | 追问超时 | 视觉编码 | 缓存写入 | 变化判断 | 状态报告 | 排队 |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| London 1 FPS | 原问题 | 70 | 33 | 31 | 2 | 1/3 | 202 | 223 | 1197 | 403 | 0.18 |
| London 1 FPS | 简答 | 70 | 33 | 33 | 0 | 1/3 | 207 | 238 | 282 | 415 | 0.10 |
| London 2 FPS | 原问题 | 37 | 66 | 40 | 26 | 3/3 | 211 | 255 | 1232 | 359 | 673 |
| London 2 FPS | 简答 | 37 | 66 | 40 | 26 | 2/3 | 222 | 269 | 291 | 356 | 794 |
| Tokyo 1 FPS | 原问题 | 92 | 43 | 41 | 2 | 1/4 | 201 | 226 | 1247 | 345 | 0.09 |
| Tokyo 1 FPS | 简答 | 92 | 43 | 43 | 0 | 0/4 | 202 | 229 | 266 | 327 | 0.10 |

最后五列为对应阶段实际发生时的中位毫秒数。视觉编码包含视觉塔和重采样器。输入预处理、指令前缀、刷新重写、缓存维护和内存检查等另计。计时在 MLX 实际完成各阶段后读取，引入同步开销。各列覆盖的帧不同，不能相加当作一次延迟。1 FPS 每组都只比较了三次画面。2 FPS 两组分别比较了四次、六次，丢弃帧和重置时机不同，不能把耗时差全归于提示词。

2 FPS 每帧预算 500 ms，两组普通更新中位数分别为 575 和 600 ms。程序清空队列后，原问题组共做了 12 次初始化，简答组做了 14 次，均含首次。初始化中位耗时超过 1 秒，积压和重置会反复发生。每 10 秒追问一次，时限 3 秒。按时返回的追问中，源帧年龄均未超过 2.5 秒。此前每两帧一组的 3.1 FPS 压力回放使用另一种提交方式，单列记录。

## 能复核的错误

| Tokyo 第 132 帧，候选菜单打开 | Tokyo 第 134 帧，候选菜单已关闭 |
|---|---|
| ![候选列表仍显示 Tokyo](../benchmarks/integration/minicpm-stages/tokyo-132.jpg) | ![输入框保留 Tokyo，列表关闭](../benchmarks/integration/minicpm-stages/tokyo-134.jpg) |

两组最后一次都比较了这两帧，日期栏始终为空。原问题组回答 YES，但解释成用户清除了日期。简答组回答 NO，漏掉菜单关闭。此前的缓存历史受队列丢弃影响，不能凭这一对断言改短问题必然导致漏判。

[Tokyo 第 33 帧](../benchmarks/integration/minicpm-stages/tokyo-33.jpg)和第 65 帧的原始文件 SHA-256 相同。两组都在第 33 帧正确读出 `Where are you going?`，在第 65 帧返回与下方复选框有关的错误文字。两次源图相同，缓存历史和时间位置不同。及时返回没有保证正确读值。

## 正确性与接入决定

按[预先记录的顺序和分组](minicpm-plan.md)重跑两组数据，各跑原问题与简答两轮。每点问四个问题，额外图像编码均为零。原题每点先输入三帧，新页每点输入一帧，只在同组内比较时间。耗时合计含像素检查、缓存更新和一次复合核验，不含加载及其余三道诊断题。最后一列只看复合核验的正确性和 2.5 秒时限，不能据此授权输入。

| 输入 | 变化比较 | 弹窗 | 原文 | 实际值 | 复合核验 | 漏报阻挡 | 缓存刷新 | 核验合计 | 及时且正确 |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|
| 原三页 | 原问题 | 12/12 | 6/12 | 8/12 | 8/12 | 3 | 11 | 47.34 秒 | 1/12 |
| 原三页 | 简答 | 12/12 | 6/12 | 8/12 | 7/12 | 3 | 5 | 31.03 秒 | 3/12 |
| 另三页 | 原问题 | 14/14 | 7/14 | 3/14 | 8/14 | 2 | 10 | 33.97 秒 | 2/14 |
| 另三页 | 简答 | 14/14 | 8/14 | 2/14 | 9/14 | 2 | 6 | 20.59 秒 | 9/14 |

原三页的复合问题要求有阻挡返回 `BLOCKED`，否则抄录字段原文。只有独立弹窗题忽略大小写，字段名、空格、大小写和占位符都按原标注评分。航班页按输入框中的占位符 `City or airport` 评分，带上方字段标签的回答计错。两套输入共 26 个检查点，两组各有 16 个复合回答正确。单独询问弹窗，两组均为 26/26，复合问题却各漏掉 5/5 个阻挡。样本仅包含两类相似弹窗，不能据此推断其他应用上的表现。

**简答的部分提速来自漏刷新。** 原三页中，比较生成的累计耗时从 12.55 秒降到 3.16 秒。简答组在三次关闭弹窗时均回答 NO，状态报告累计耗时也从 9.34 秒降到 5.25 秒。景点页关闭弹窗后，原问题组返回 `Rome`，简答组的复合回答变成了 `Where are you going?`。另三页的简答组多答对一个复合问题，但少答对一个实际值问题。将四问全部完成的时间和相互矛盾的答案一起考虑，原三页两组各有 12、11 次过期，另三页各有 11、5 次过期。

**不把简答或复合核验接入原生执行。** 本轮没有新发远程请求，也没有证据证明能在真实任务中省下请求。沿用此前 Terra 在原三页复合核验 12/12 的记录，另三页没有同题远程对照。未发送桌面输入，未验证任务完成率、误点或假完成。下一步见[更新后的计划](minicpm-plan.md)。

## 复核与重跑

本机复现包 `runs/helljumper-minicpm-stages-2026-12-21.zip` 包含 10 份原始推理日志、两段录像的原始帧、两组标注、脚本和测试，不含模型权重。将它解压到单独的 `28bc801` 工作副本，按下列步骤复核，无需调用模型。

```sh
shasum -a 256 -c runs/mini-stages/files.sha256
uv sync --locked --python 3.12
.venv/bin/python -m research.minicpm_review runs/mini-stages --out runs/audit.json
cmp runs/audit.json benchmarks/integration/minicpm-stages-2026-12-21.json
.venv/bin/python -m pytest -q tests/test_minicpm_study.py
```

在支持 MLX 的 Mac 上重跑真实推理需要已验证的同版本权重。下列 Bash 命令会向新目录写入日志。新测的耗时、丢帧和答案可能变化，不应覆盖先前的证据。

```bash
set -eu
uv sync --locked --python 3.12 --extra macos --extra mlx
out=runs/mini-replay-stages
mkdir "$out"
for spec in london-b:1:full london-b:1:brief london-b:2:brief london-b:2:full tokyo-b:1:brief tokyo-b:1:full
do
  IFS=: read -r city fps variant <<< "$spec"
  extra=()
  if [ "$variant" = brief ]; then extra=(--brief-comparison); fi
  .venv/bin/python -m research.travelhub_soak "runs/mac21/$city" --minicpm --study-fps "$fps" --probe-ms 10000 "${extra[@]}" --out "$out/$city-$fps-$variant.jsonl"
done
for spec in original:full original:brief pages:brief pages:full
do
  .venv/bin/python -m research.minicpm_study "$out" --source "${spec%:*}" --variant "${spec#*:}"
done
.venv/bin/python -m research.minicpm_review "$out" --out "$out/results.json"
```
