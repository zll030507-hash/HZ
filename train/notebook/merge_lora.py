"""把 LoRA 权重合并进基座模型，保存为完整模型（vLLM 和以后部署都用合并后的模型）。在训练环境（ms-swift 所在环境）中运行。

用法（在解压后的 eduvision/ 目录下）：
    python train/notebook/merge_lora.py --adapter output/exp04_qwen3-1.7b_v4/v0-20261006-084236/checkpoint-630 --out output/merged/exp04
输出：output/merged/exp04/（约 3.5 GB，bf16）
"""
import argparse

import torch
from modelscope import snapshot_download
from peft import PeftModel
from transformers import AutoModelForCausalLM, AutoTokenizer


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default="Qwen/Qwen3-1.7B")
    ap.add_argument("--adapter", required=True)
    ap.add_argument("--out", required=True)
    args = ap.parse_args()
    path = snapshot_download(args.base)
    tok = AutoTokenizer.from_pretrained(path)
    model = AutoModelForCausalLM.from_pretrained(path, dtype=torch.bfloat16)
    model = PeftModel.from_pretrained(model, args.adapter).merge_and_unload()
    model.save_pretrained(args.out, safe_serialization=True)
    tok.save_pretrained(args.out)
    print(f"已保存合并后的模型：{args.out}")


if __name__ == "__main__":
    main()
