#!/usr/bin/env bash
# 实验 02：Qwen3-0.6B 对照。只换基座模型，其余参数与实验 01 完全相同（每次只改一个变量）
# 目的：看更小的模型能否达标——更快、更省显存，部署更容易
# 用法（在解压后的 eduvision/ 目录下）：bash train/configs/exp02_qwen3-0.6b.sh
set -euo pipefail
cd "$(dirname "$0")/../.."
EXP=exp02_qwen3-0.6b MODEL=Qwen/Qwen3-0.6B bash train/configs/exp01_qwen3-1.7b.sh
