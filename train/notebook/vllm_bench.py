"""用 vLLM 测合并后模型的真实推理速度，并在测试集上输出结果（带回本地算分，确认换推理引擎后准确率不变）。
在 vLLM 虚拟环境中运行：
    /mnt/workspace/vllm-env/bin/python train/notebook/vllm_bench.py --model output/merged/exp04 --name exp04_vllm
输出：
    output/results/<name>.raw.jsonl   每句：id、原始输出（与 infer_test.py 格式相同，可直接用 scripts/eval/score_model.py 算分）
    output/results/<name>.meta.json   单句延迟（一次只处理一句，模拟线上一位家长说一句话）p50 / p95 / 最大值、
                                      批量吞吐（300 句一起处理）、输出 token 数、vLLM 版本、GPU
贪心解码（temperature=0），最多输出 160 个 token；对话模板 enable_thinking=False，与训练和 infer_test.py 一致。
"""
import argparse
import json
import re
import time
from pathlib import Path

THINK = re.compile(r"<think>.*?</think>\s*", re.S)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", required=True)
    ap.add_argument("--name", required=True)
    ap.add_argument("--data", default="data/test_input.jsonl")
    ap.add_argument("--latency-samples", type=int, default=100)
    ap.add_argument("--gpu-mem", type=float, default=0.85)
    ap.add_argument("--spec", choices=["none", "ngram", "suffix"], default="none",
                    help="推测解码：ngram 从已有内容找重复片段；suffix 记住之前请求的输出（适合结构固定的 JSON）")
    ap.add_argument("--spec-k", type=int, default=8, help="每次最多猜几个 token")
    ap.add_argument("--warm-data", default="data/val.jsonl", help="预热用的句子（验证集，不是测试集）；suffix 用它建立初始缓存")
    ap.add_argument("--warm-n", type=int, default=50)
    args = ap.parse_args()

    import vllm
    from vllm import LLM, SamplingParams

    spec = None
    if args.spec == "ngram":
        spec = {"method": "ngram", "num_speculative_tokens": args.spec_k, "prompt_lookup_min": 2, "prompt_lookup_max": 5}
    elif args.spec == "suffix":
        spec = {"method": "suffix", "num_speculative_tokens": args.spec_k}
    rows = [json.loads(line) for line in open(args.data, encoding="utf-8") if line.strip()]
    llm = LLM(model=args.model, dtype="bfloat16", max_model_len=1024, gpu_memory_utilization=args.gpu_mem, seed=0,
              **({"speculative_config": spec} if spec else {}))
    tok = llm.get_tokenizer()

    def to_prompt(messages):
        msgs = [m for m in messages if m["role"] != "assistant"]
        return tok.apply_chat_template(msgs, tokenize=False, add_generation_prompt=True, enable_thinking=False)

    prompts = [to_prompt(r["messages"]) for r in rows]
    sp = SamplingParams(temperature=0, max_tokens=160)

    # 预热（编译、CUDA graph；suffix 同时建立缓存，模拟线上已经处理过一些请求）。用验证集，不用测试集
    warm = [to_prompt(json.loads(line)["messages"]) for line in open(args.warm_data, encoding="utf-8") if line.strip()]
    for p in warm[:args.warm_n]:
        llm.generate([p], sp, use_tqdm=False)

    lat, out_tokens = [], []
    for p in prompts[:args.latency_samples]:                              # 单句延迟：一次一句
        t0 = time.perf_counter()
        o = llm.generate([p], sp, use_tqdm=False)[0]
        lat.append(time.perf_counter() - t0)
        out_tokens.append(len(o.outputs[0].token_ids))

    t0 = time.perf_counter()                                              # 批量：300 句一起
    outs = llm.generate(prompts, sp, use_tqdm=False)
    batch_seconds = time.perf_counter() - t0

    out_dir = Path("output/results")
    out_dir.mkdir(parents=True, exist_ok=True)
    with open(out_dir / f"{args.name}.raw.jsonl", "w", encoding="utf-8") as f:
        for r, o in zip(rows, outs):
            f.write(json.dumps({"id": r["id"], "output": THINK.sub("", o.outputs[0].text).strip()}, ensure_ascii=False) + "\n")

    s = sorted(lat)
    pick = lambda q: round(s[min(len(s) - 1, int(q * len(s)))], 3)     # noqa: E731
    in_tokens = [len(tok(p)["input_ids"]) for p in prompts[:args.latency_samples]]
    import torch
    meta = {
        "name": args.name, "model": args.model, "engine": f"vllm {vllm.__version__}", "spec": spec, "n": len(rows),
        "warm_up": f"{min(args.warm_n, len(warm))} 句（{args.warm_data}）",
        "latency_single_s": {"p50": pick(0.5), "p95": pick(0.95), "max": round(s[-1], 3), "n": len(s)},
        "batch_seconds": round(batch_seconds, 2), "throughput_per_s": round(len(rows) / batch_seconds, 1),
        "tokens_in_mean": round(sum(in_tokens) / len(in_tokens), 1),
        "tokens_out_mean": round(sum(out_tokens) / len(out_tokens), 1),
        "ms_per_out_token": round(1000 * sum(lat) / max(1, sum(out_tokens)), 2),
        "gpu": torch.cuda.get_device_name(0), "date": time.strftime("%Y-%m-%d %H:%M"),
    }
    (out_dir / f"{args.name}.meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(meta, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
