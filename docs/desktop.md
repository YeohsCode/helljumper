# P2 指定窗口操作

`helljumper windows` 列出可见应用、窗口编号与几何区域，省略文档标题。下列命令的 ID 是目标窗口的十进制编号。读取时优先使用辅助功能 AX，无匹配时仅对该窗口进行本地 Vision OCR。AX 需要辅助功能授权，OCR 需要屏幕录制授权。坐标原点为窗口左上角，范围 0 到 1。

```bash
uv run --extra macos helljumper windows
uv run --extra macos helljumper locate --window ID --label "Pretty-print"
uv run --extra macos helljumper locate --window ID --label "Pretty-print" --role AXCheckBox
uv run --extra macos helljumper locate --window ID --label "Pretty-print" --source ocr
```

默认只读。显式添加 `--press` 将执行一次 AXPress，仅接受唯一、启用、仍在前台且几何区域未变的 AX 匹配项。匹配多项返回 `ambiguous`，动作下发返回 `sent`。复选框有可读值时，程序还会比较操作前后的值。

`helljumper input --window ID` 每次只接受一个操作。窗口已移动、失焦、控件跨窗口或授权不足时停止。输入内容经标准输入传入，默认不打印控件正文或输入文字。

| 选项 | 行为 |
|---|---|
| --focus | 将指定窗口置前并核对焦点 |
| --focus-document | 聚焦窗口内唯一的网页正文 |
| --scroll down / --scroll up | 使用 Page Down 或 Page Up 翻页，单行输入框聚焦时拒绝 |
| --shortcut find / escape / location / tab / back_tab / next_tab | 向目标进程发送命名快捷键 |
| --text-stdin | 向已聚焦的非安全文本框选区插入一行可打印文字，不使用剪贴板，不提交 |

## P2 实机记录

[原生定位](../benchmarks/desktop/native.jsonl)和[输入记录](../benchmarks/desktop/input.jsonl)来自隔离的 Chromium 窗口。CLI 用 OCR 找到 Pretty-print，用 AX 切换复选框并读取前后状态。另记录了聚焦、查找、翻页和地址栏写入。

[定位脚本](../research/check_native.py)和[输入脚本](../research/check_input.py)现在打开本地[流式实验汇总](../benchmarks/streaming/summary.json)。运行需要 macos extra、Playwright、Chromium、屏幕录制和辅助功能权限。
