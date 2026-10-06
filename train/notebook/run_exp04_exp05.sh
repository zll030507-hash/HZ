#!/usr/bin/env bash
# 依次训练 exp04、exp05，并各自在测试集上推理（一个跑完再跑下一个，避免同时占用显存）
# 用法（在解压后的 eduvision/ 目录下）：nohup bash train/notebook/run_exp04_exp05.sh > output/run_exp04_exp05.log 2>&1 &
set -uo pipefail
cd "$(dirname "$0")/../.."
for pair in "exp04:exp04_qwen3-1.7b_v4" "exp05:exp05_qwen3-1.7b_seed2"; do
  name=${pair%%:*}; exp=${pair#*:}
  echo "===== $(date '+%H:%M') 开始训练 $exp"
  bash "train/configs/${exp}.sh" || { echo "===== 失败：$exp 训练失败"; continue; }
  ckpt=$(grep -oE "best_model_checkpoint: \S+" "output/${exp}.log" | tail -1 | awk '{print $2}')
  echo "===== $(date '+%H:%M') $exp 训练完成，best checkpoint: $ckpt，开始推理"
  python train/notebook/infer_test.py --adapter "$ckpt" --name "$name" || echo "===== 失败：$name 推理失败"
  echo "===== $(date '+%H:%M') $name 完成"
done
echo "===== 全部完成"
