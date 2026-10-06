"""给训练出的小模型算分：读取 Notebook 推理的原始输出（train/notebook/infer_test.py 产出），按线上同样的解析与路由逻辑评测，
结果并入 data/eval/v1/results/summary.json，可与基线（keyword / turbo / plus）直接对比。

用法（在 newhackersong/ 目录下）：
    backend/.venv/Scripts/python scripts/eval/score_model.py --raw data/eval/v1/results/exp01.raw.jsonl --name exp01
    [--meta data/eval/v1/results/exp01.meta.json]
解析失败（输出不是合规 JSON）时按"退回关键词规则"计算路由（部署时实际会先降级到千问 API，这里取保守口径）。
"""
import argparse
import json
from pathlib import Path

import baseline
from baseline import DATA, read_jsonl, summarize_api
from app import understanding


def main() -> None:
    ap = argparse.ArgumentParser(description="小模型算分")
    ap.add_argument("--raw", required=True)
    ap.add_argument("--name", required=True)
    ap.add_argument("--meta", default=None)
    ap.add_argument("--test", default=str(DATA / "eval/v1/test.jsonl"))
    args = ap.parse_args()

    rows = read_jsonl(Path(args.test))
    raw = {r["id"]: r["output"] for r in read_jsonl(Path(args.raw))}
    missing = [r["id"] for r in rows if r["id"] not in raw]
    if missing:
        raise SystemExit(f"原始输出缺少 {len(missing)} 句，例如 {missing[:3]}")
    for k in understanding.STATS:
        understanding.STATS[k] = 0
    preds = {}
    for r in rows:
        pred, error = None, None
        try:
            pred = understanding.parse(raw[r["id"]]).model_dump()
        except Exception as e:                      # 与线上一致：任何解析异常都视为不可用
            understanding.STATS["failed"] += 1
            error = type(e).__name__
        preds[r["id"]] = {"id": r["id"], "pred": pred, "calls": 1, "error": error, "latency": 0.0}
    meta = json.loads(Path(args.meta).read_text(encoding="utf-8")) if args.meta else {}
    result = summarize_api(rows, preds, {"json": dict(understanding.STATS), "usage": {}})
    result["latency_s"] = meta.get("latency_single_s", {})
    for k in ("calls_api", "tokens_total", "tokens_per_call"):
        result.pop(k, None)
    summary_path = DATA / "eval/v1/results/summary.json"
    summary = json.loads(summary_path.read_text(encoding="utf-8")) if summary_path.exists() else {}
    summary[args.name] = {"model": meta.get("base", "?"), "adapter": meta.get("adapter"), "gpu": meta.get("gpu"), **result}
    summary_path.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")

    def brief(v):
        a = v["all"]
        return {"route_acc": a["route"]["accuracy"], "human_recall": a["route"]["human_recall"],
                "missed_human": a["route"]["missed_human"], "intent_acc": a["intent"]["accuracy"],
                "intent_f1": a["intent"]["macro_f1"], "h_recall": a["h"]["recall"], "failed": a["failed"]}
    print(json.dumps({k: brief(summary[k]) for k in ("turbo", "plus", args.name) if k in summary}
                     | {"json": result["json"], "latency": result["latency_s"]}, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    baseline.progress("算分中…")
    main()
