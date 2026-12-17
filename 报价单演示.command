#!/bin/zsh
set -eu
cd "${0:A:h}"
export HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1
if [[ -x .local/all/bin/python ]]; then
    python_command=(.local/all/bin/python)
elif command -v uv >/dev/null; then
    python_command=(uv run --offline --locked --extra macos --extra mlx python)
else
    print '请先按 README 安装本地推理环境。'
    exit 1
fi
exec "${python_command[@]}" fixtures/quote/demo.py --vision --instruction '等报价单加载完成，打开供应商 B 的报价。如果出现重试提示，先告诉我' "$@"
