#!/usr/bin/env bash
# 在单独的虚拟环境中安装 vLLM（vLLM 会安装自己需要的 torch 版本，装进训练环境可能破坏 ms-swift）
# 用法（在解压后的 eduvision/ 目录下）：bash train/notebook/setup_vllm.sh      （约 5～10 分钟）
# 环境位置：/mnt/workspace/vllm-env（在持久目录里，实例重启后一般还在）
set -euo pipefail
cd "$(dirname "$0")/../.."
mkdir -p output
python -m venv /mnt/workspace/vllm-env
/mnt/workspace/vllm-env/bin/pip install -q --upgrade pip
/mnt/workspace/vllm-env/bin/pip install -q vllm "modelscope>=1.18.1" "arctic-inference==0.1.1"   # modelscope：魔搭 Notebook 默认 VLLM_USE_MODELSCOPE=True；arctic-inference：suffix 推测解码需要（vLLM 0.31.0 要求 0.1.1）
/mnt/workspace/vllm-env/bin/python - <<'EOF' | tee output/env_vllm.txt
import torch, vllm, transformers
print("vllm:", vllm.__version__)
print("torch:", torch.__version__)
print("transformers:", transformers.__version__)
print("cuda:", torch.cuda.is_available(), torch.cuda.get_device_name(0) if torch.cuda.is_available() else "-")
EOF
