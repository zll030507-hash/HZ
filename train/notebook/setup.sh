#!/usr/bin/env bash
# 魔搭 Notebook 环境准备：安装固定版本的 ms-swift，并记录实际环境（写入 output/env.txt，训练记录要用）
# 用法（在解压后的 eduvision/ 目录下）：bash train/notebook/setup.sh
set -euo pipefail
cd "$(dirname "$0")/../.."
mkdir -p output

pip install -q "ms-swift==4.5.3"

{
  echo "date: $(date '+%Y-%m-%d %H:%M')"
  python - <<'EOF'
import importlib
for name in ("swift", "torch", "transformers", "peft", "modelscope"):
    try:
        m = importlib.import_module(name)
        print(f"{name}: {getattr(m, '__version__', '?')}")
    except Exception as e:
        print(f"{name}: 未安装（{type(e).__name__}）")
import torch
print("cuda:", torch.cuda.is_available(), torch.cuda.get_device_name(0) if torch.cuda.is_available() else "-")
EOF
  nvidia-smi --query-gpu=name,memory.total --format=csv,noheader || true
} | tee output/env.txt

python - <<'EOF'
import json
for f in ("data/train.jsonl", "data/val.jsonl", "data/test_input.jsonl"):
    n = sum(1 for _ in open(f, encoding="utf-8"))
    print(f"{f}: {n} 行")
EOF
