#!/usr/bin/env bash
# 实验 05：与实验 01 完全相同（Qwen3-1.7B、数据 v2），只换随机种子 42 → 2026
# 目的：测出同一配置下测试集分数的正常波动，判断实验之间的差异是否真实
# 用法（在解压后的 eduvision/ 目录下）：bash train/configs/exp05_qwen3-1.7b_seed2.sh
set -euo pipefail
cd "$(dirname "$0")/../.."
EXP=exp05_qwen3-1.7b_seed2 SEED=2026 bash train/configs/exp01_qwen3-1.7b.sh
