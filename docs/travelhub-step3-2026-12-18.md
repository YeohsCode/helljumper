# TravelHub 第三步实测 · 2026-12-18

**结果：未通过，未完成任何实际点击或输入。** 本轮推进了真实运行并修复了控制层的假完成漏洞，不能把模型曾输出的完成事件当作成功。当前仍无法证明这一 EfficientStream-0.8B/MLX 路径具有可靠的桌面定位和状态理解能力。

## 首轮真实运行

入口为 `assist --mode stream --background --bits 4 --max-pixels 230400 --execute`。窗口位于副屏 x=-1900、y=750，1280×900；视频进入真实 EfficientStream，Terra 收到的图片数为 0，任务会话持续复用。

`runs/macos-20261218/travelhub-step3-01.jsonl` 记录了以下真实输出：

- 命名输入框定位两次分别返回 `Yes, found: true, x=100, y=100` 和 `Yes, found=1, x=100, y=100`，均不符合接口格式，被拒绝。没有对这些坐标补齐 JSON、硬编码修复或放松检查。
- 缓存读取还曾把首页的 London 推荐卡误说成已输入的目的地，把 `Sign in or create account` 横幅误说成弹窗。
- 没有任何实际 input receipt，Terra 却用 DONE 报告无法继续；旧条件检查把含有预期结果的条件交给小模型，得到两次 `YES`，触发了错误的 `model_confirmed_completion`。
- 已人工核对该条件对应的真实源帧 80：目的地框仍显示 `Where are you going?`，没有 Paris 建议或选择。因此本轮按失败处理。原始错误事件保持原样，另写 assessment，不覆盖证据。

评估副本：[真实失败摘要](../benchmarks/integration/travelhub-step3-failure-2026-12-18.json)。PNG 仅存于本机 `.local/macos-reviews/travelhub-step3-01/004-plan-80.png`，用于核对实际画面，没有发给规划模型。

## 控制层修复

1. 任务成功必须有真实已发送且已确认的输入；零输入、未确认输入、最近仍有失败操作时，拒绝完成。这个约束只阻止明显矛盾的完成声明，不证明用户目标已经达成。
2. STOP 与 DONE 分离。DONE 不再允许携带“无法执行”等报告文字；STOP 必须附原因。连续两次定位不可用时停止任务，避免同一路径反复消耗请求。
3. 去掉直接解释小模型 YES/NO 为成功的路径。条件检查先用固定的中性问题从缓存读取事实，预期条件不传给 EfficientStream；同一 Terra 会话再以文字事实核对条件。缺少事实、状态过期或没有配置核对器时返回不可用。
4. `CONFIRMED` 只允许在 `verify_condition` 子请求中出现，不能当作任务动作。核对请求不接受执行计划，仍不发送图片。
5. 增加实际输入前后的本机复核帧。采集默认上限降至 1280 宽，模型编码预算仍单独记录；完整源图保留数由 32 降至 16，覆盖 4 FPS 下的 2.5 秒时效边界。没有放松内存保护。

## 新判定的真实回归与实际限制

`research/check_condition_judge.py` 使用首轮已经记录的真实缓存原文，再实际调用 Terra，未构造模型回答。原文包括 `Search button: Search`，目的地是 `Where are you going?`。

- “搜索控件包括 Search 按钮”：实际输出 CONFIRMED。
- “目的地已输入 Paris 且已选中建议”：实际输出 WAIT，未确认。
- 两次复用同一 thread，image_inputs=0。副本见 [历史文字证据回归](../benchmarks/integration/condition-judge-recorded-2026-12-18.json)。这只验证文字证据核对，不代表现场视频理解或 GUI 操作通过。

另外执行了原始 BF16 与现场修复后的复验：

| 本机路径（`runs/macos-20261218/`） | 实际结果 |
| --- | --- |
| `video-state-bf16-01/` | 首次模型输出前触发真实 pressure level 2；没有 BF16 定位结果，不能排除或归因量化问题 |
| `video-state-condition-01/` | 运行中 pressure level 2，未完成条件联调 |
| `video-state-condition-02/` | 已取得两次真实持续规划调用；对不足以支持按钮存在的事实返回 WAIT，随后 pressure level 2；未完成现场负例检查 |
| `travelhub-step3-02.*` | 修复后的短闭环再次启动，但在模型输出前被内存保护拦截；没有输入、没有任务得分 |

没有终止其他用户应用，也没有绕过压力检查。代码格式及 48 项工程测试通过；它们不证明定位、模型语义、桌面能力或任务通过。

## 当前阻塞

持续视频、缓存追问、文字规划会话能够运行，但缓存回答的准确性和命名目标坐标尚不可靠。尤其不能把“能持续编码”理解为“已经能可靠操作 GUI”。原始 BF16 对照没有拿到输出，MLX 适配与 checkpoint 能力的影响尚未分离。

继续短闭环需要先取得可靠的真实定位输出，并验证视觉状态事实；不能用 AX 控件、OCR、猜坐标或单帧截图模型替代后再把结果记为这条流式方案成功。
