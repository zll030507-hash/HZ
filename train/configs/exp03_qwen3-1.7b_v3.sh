#!/usr/bin/env bash
# 实验 03：Qwen3-1.7B，数据 v3。只换数据，其余参数与实验 01 完全相同（每次只改一个变量）
# 数据 v3 = v2.1 + 手写 68 条（明确要人工、短句不满、孩子安全、对照样本）+ 修正 1 条错标 + 规范 v2.2（无提问的 advice → statement，390 条）
# 目的：修复 exp01 把"找负责人"当成越权、问题类型偏向 advice 的问题
# 用法（在解压后的 eduvision/ 目录下）：bash train/configs/exp03_qwen3-1.7b_v3.sh
set -euo pipefail
cd "$(dirname "$0")/../.."
EXP=exp03_qwen3-1.7b_v3 DATA_DIR=data/v3 bash train/configs/exp01_qwen3-1.7b.sh
