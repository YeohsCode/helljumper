# OSWorld 2.1 环境推进 · 2026-12-18

固定任务、源码及 evaluator 版本仍以 `benchmarks/osworld/source.json` 为准。052 的 task SHA-256 为 `88c139f58cbfa48c0d0a927e6e4f6c2cf474b97183fa38934e23bd3de8e0dda4`；没有改任务条件、站点或评分逻辑。

## 实际环境准备

磁盘腾出空间后，已下载并验证 Ubuntu 官方系统盘：

- revision：`6e16459a2feb5a8f1ed65babcfe7a2a6205d049d`
- 压缩包：14,891,811,084 bytes；SHA-256 `14b08aa7ba6c023ecb91d46de8df5de32af4d1d6bd75ea925519caf9677fc8b3`
- 解压盘：SHA-256 `28b617987f3edf14edd835069cdde6a6e4708be8e4ae4eb957200d5da335186a`
- Docker 镜像：`happysixd/osworld-docker@sha256:0e6497a9295647cf05bf2b2af522fdd79bdeba2737595259cab310a3bcf6baa9`

TravelHub 使用官方 OSWorld-web 所固定的 `9b664c60c040d4d5f709367a616bf21b2f0765ff`，实际执行 `npm ci`、生产构建并启动。未禁用 anti-devtools，未向 agent 暴露 DOM、API 或任务内部状态。052 不需要单独的素材文件；其他任务的素材准备仍未据此确认。

运行时 Python 单独位于 `.local/osworld/runner`；实际依赖清单保存在 `runs/osworld-env-20261218/runner-requirements.txt`。生成的 runtime overlay 延迟导入无关连接器，保留任务、动作与 evaluator 的实际实现。后续运行还加入有界的 setup 策略：单次环境 setup，Chrome 连接重试前检查真实 guest 进程/容器存活。每轮记录 overlay 源码摘要，避免将本机修改描述为原样上游运行环境。

## 已执行的环境尝试

| 本机证据目录（均位于 `runs/osworld-env-20261218/`） | 结果 | 解释范围 |
| --- | --- | --- |
| `boot-display/` | guest 4 GiB 大于外层 Colima 实际可用 RAM，启动被拒绝 | 环境失败 |
| `boot-display-6g/` | 官方 Ubuntu 真正启动；1920×1080 桌面与连续帧就绪；453.61 秒 | Docker 启动验证，无任务成绩 |
| `planner-reference-01/` | runner 缺少 tqdm | episode 开始前失败 |
| `planner-reference-02/` | Chrome 启动时 Docker 被 OOM kill，ExitCode 137；0 次模型决策 | 环境失败；score=null |
| `native-boot-01/` | 同一 Ubuntu 系统盘在本机 QEMU 中真正启动；78.76 秒 | 本机替代 provider 的启动验证，无任务成绩 |
| `native-hybrid-01/` | 完成官方 052 setup，收到两帧；首次流式更新前实际内存 pressure=2，观察器停止 | score=null；没有模型决策，不计任务失败分 |

Docker OOM 后，上游仍重试连接已经退出的 guest。这是实际浪费运行时间的问题，已增加真实存活检查；没有通过虚假 liveness 或放宽内存保护继续运行。

## 本机原生 QEMU provider 的边界

`benchmarks/osworld/native_qemu.py` 使用 Homebrew QEMU **11.1.4**，实际记录二进制 SHA-256、完整参数和硬件设置。固件来自上述固定 Docker 镜像，OVMF SHA-256 为 `cf2da719c3c64b94b6effc9a7c1188b6d635f319af9db12b1b2e669952c9a8c2`。

仍是 x86 Ubuntu、TCG、4 GiB guest RAM、4 vCPU、Nehalem-v1 CPU；每次创建全新 QCOW2 overlay，原系统盘保持只读。截图通过真实 QEMU screendump 获取。环境清理只终止本轮持有的进程，删除本轮 overlay。没有快照保存或磁盘扩容能力时明确报错。

显式选择 `--provider mac-qemu`，默认仍为 Docker。上游 DesktopEnv 的固定 provider-name 枚举内沿用 Docker 的一次性磁盘生命周期接口，但实际工厂构造的是原生 QEMU Provider，结果标记 `mac-native-qemu-tcg` 并记录真实 runtime 身份，不能把它解释为 Docker reference 或 Skydive 环境等价。

网站通过 QEMU user networking 与来宾 socat 转发到本机生产服务器。官方 setup 与 evaluator 的 cookie/state 访问保留；agent 只有屏幕与受限桌面动作。

本机原生运行减少了 Colima、Rosetta 和 Docker 的额外负担，但首轮 hybrid 仍在首次更新前触发真实 pressure=2（可用内存估计 9.84 GiB）。没有放宽独立 pressure 门槛、5% 底线或 1 GiB 余量。
