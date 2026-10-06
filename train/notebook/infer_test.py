"""在测试集上推理（魔搭 Notebook，GPU）：基座模型 + LoRA，贪心解码，输出每句的原始文本，带回本地算分。

用法（在解压后的 eduvision/ 目录下）：
    python train/notebook/infer_test.py --adapter output/exp01_qwen3-1.7b/v0-xxx/checkpoint-xxx --name exp01
    python train/notebook/infer_test.py --adapter ... --name smoke --limit 5 --show       # 冒烟测试：看输出格式
输出：
    output/results/<name>.raw.jsonl    每句：id、原始输出
    output/results/<name>.meta.json    模型、checkpoint、批量耗时、单句延迟（p50 / p95）、GPU
推理用 transformers 的对话模板（enable_thinking=False），与以后 vLLM 部署时一致。
"""
import argparse
import json
import re
import time
from pathlib import Path

import torch
from modelscope import snapshot_download
from peft import PeftModel
from transformers import AutoModelForCausalLM, AutoTokenizer

THINK = re.compile(r"<think>.*?</think>\s*", re.S)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default="Qwen/Qwen3-1.7B")
    ap.add_argument("--adapter", default=None, help="LoRA checkpoint 目录；不填则评测基座模型本身")
    ap.add_argument("--name", required=True)
    ap.add_argument("--data", default="data/test_input.jsonl")
    ap.add_argument("--batch", type=int, default=16)
    ap.add_argument("--latency-samples", type=int, default=50, help="逐句（batch=1）测延迟的句数")
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--show", action="store_true", help="打印每句输出")
    args = ap.parse_args()

    rows = [json.loads(line) for line in open(args.data, encoding="utf-8") if line.strip()]
    if args.limit:
        rows = rows[:args.limit]
    path = snapshot_download(args.base)
    tok = AutoTokenizer.from_pretrained(path)
    tok.padding_side = "left"
    model = AutoModelForCausalLM.from_pretrained(path, torch_dtype=torch.bfloat16, device_map="cuda")
    if args.adapter:
        model = PeftModel.from_pretrained(model, args.adapter)
        model = model.merge_and_unload()          # 合并后推理更快，与部署时一致
    model.eval()

    def prompts(batch):
        return [tok.apply_chat_template(r["messages"], tokenize=False, add_generation_prompt=True, enable_thinking=False)
                for r in batch]

    @torch.no_grad()
    def generate(batch):
        enc = tok(prompts(batch), return_tensors="pt", padding=True).to(model.device)
        out = model.generate(**enc, max_new_tokens=160, do_sample=False, pad_token_id=tok.pad_token_id or tok.eos_token_id)
        texts = tok.batch_decode(out[:, enc["input_ids"].shape[1]:], skip_special_tokens=True)
        return [THINK.sub("", t).strip() for t in texts]

    generate(rows[:2])                            # 预热
    results, t0 = [], time.perf_counter()
    for i in range(0, len(rows), args.batch):
        batch = rows[i:i + args.batch]
        for r, text in zip(batch, generate(batch)):
            results.append({"id": r["id"], "output": text})
            if args.show:
                print(r["messages"][-1]["content"].split("\n")[-1], "\n  →", text)
    batch_seconds = time.perf_counter() - t0

    lat = []
    for r in rows[:args.latency_samples]:         # 单句延迟：更接近线上一次一句的情况
        torch.cuda.synchronize()
        s = time.perf_counter()
        generate([r])
        torch.cuda.synchronize()
        lat.append(time.perf_counter() - s)
    lat.sort()
    pick = lambda q: round(lat[min(len(lat) - 1, int(q * len(lat)))], 3) if lat else None   # noqa: E731

    out_dir = Path("output/results")
    out_dir.mkdir(parents=True, exist_ok=True)
    with open(out_dir / f"{args.name}.raw.jsonl", "w", encoding="utf-8") as f:
        for r in results:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    meta = {"name": args.name, "base": args.base, "adapter": args.adapter, "n": len(results),
            "batch": args.batch, "batch_seconds": round(batch_seconds, 1),
            "latency_single_s": {"p50": pick(0.5), "p95": pick(0.95), "n": len(lat)},
            "gpu": torch.cuda.get_device_name(0), "date": time.strftime("%Y-%m-%d %H:%M")}
    (out_dir / f"{args.name}.meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(meta, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
