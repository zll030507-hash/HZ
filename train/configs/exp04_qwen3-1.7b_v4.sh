#!/usr/bin/env bash
# 实验 04：Qwen3-1.7B，数据 v4。只换数据，其余参数与实验 01 完全相同
# 数据 v4 = v2.1 + 修正 1 条错标（S0326-07）+ 规范 v2.2（无提问的 advice → statement，390 条），不加手写样本
# 目的：单独检验规则修正的效果（exp03 同时加了手写样本，无法区分是哪个改动的影响）
# 用法（在解压后的 eduvision/ 目录下）：bash train/configs/exp04_qwen3-1.7b_v4.sh
set -euo pipefail
cd "$(dirname "$0")/../.."
EXP=exp04_qwen3-1.7b_v4 DATA_DIR=data/v4 bash train/configs/exp01_qwen3-1.7b.sh
