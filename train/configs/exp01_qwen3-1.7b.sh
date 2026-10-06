#!/usr/bin/env bash
# 实验 01：Qwen3-1.7B + LoRA，初始参数（docs/training-plan.md 第五节）
# 目的：用规范 v2 数据（data/sft/v2，3,348 / 399）跑出第一个可评测的小模型，验证整条流程
# 环境：魔搭免费 Notebook（GPU），ms-swift==4.5.3（见 train/notebook/setup.sh）
# 用法（在解压后的 eduvision/ 目录下）：
#   冒烟测试：EXP=smoke MAX_STEPS=20 SAVE_STEPS=10 bash train/configs/exp01_qwen3-1.7b.sh
#   正式训练：bash train/configs/exp01_qwen3-1.7b.sh
set -euo pipefail
cd "$(dirname "$0")/../.."
mkdir -p output

EXP=${EXP:-exp01_qwen3-1.7b}
MODEL=${MODEL:-Qwen/Qwen3-1.7B}          # 从魔搭下载
MAX_STEPS=${MAX_STEPS:--1}               # -1 表示按 epoch 训练
SAVE_STEPS=${SAVE_STEPS:-50}             # 冒烟测试时设为 10，保证能存下 checkpoint
DATA_DIR=${DATA_DIR:-data}               # 数据版本目录：data（v2）、data/v3、data/v4
SEED=${SEED:-42}                         # 随机种子（同一配置换种子，用来测正常波动）

CUDA_VISIBLE_DEVICES=0 swift sft \
  --model "$MODEL" \
  --tuner_type lora \
  --dataset "$DATA_DIR/train.jsonl" \
  --val_dataset "$DATA_DIR/val.jsonl" \
  --torch_dtype bfloat16 \
  --num_train_epochs 3 \
  --max_steps "$MAX_STEPS" \
  --per_device_train_batch_size 16 \
  --per_device_eval_batch_size 16 \
  --gradient_accumulation_steps 1 \
  --learning_rate 1e-4 \
  --lora_rank 8 \
  --lora_alpha 32 \
  --lora_dropout 0.05 \
  --target_modules all-linear \
  --max_length 1024 \
  --warmup_ratio 0.05 \
  --eval_steps "$SAVE_STEPS" \
  --save_steps "$SAVE_STEPS" \
  --save_total_limit 3 \
  --logging_steps 10 \
  --seed "$SEED" \
  --data_seed "$SEED" \
  --dataloader_num_workers 4 \
  --dataset_num_proc 4 \
  --output_dir "output/$EXP" \
  2>&1 | tee "output/$EXP.log"
# 说明：
# - 数据的回答不含思考过程；ms-swift 4.x 对 Qwen3 这类混合思考模型会自动加上空的 <think></think> 前缀并且不计这部分损失，
#   推理时默认不思考（enable_thinking=False），训练与推理格式一致
# - 训练结束后日志里的 best_model_checkpoint 是验证损失最低的 checkpoint，评测用它
