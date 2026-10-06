"""阶段 ③ 基线评测：在测试集（data/eval/v1/test.jsonl，300 句）上评测现有的理解方案，作为训练小模型要超过的对照线。

评测对象：
    keyword  关键词规则（千问不可用时线上退回的 engine.match_text），只评路由和医疗识别，不花钱
    turbo    千问 API 理解（线上配置：qwen-turbo + 现有提示词，失败重试 1 次，仍失败则按线上逻辑退回关键词）
    plus     同上，模型换成 qwen-plus（对照：换更大的模型能提高多少）

用法（在 newhackersong/ 目录下）：
    backend/.venv/Scripts/python scripts/eval/baseline.py --models keyword,turbo,plus
    backend/.venv/Scripts/python scripts/eval/baseline.py --models turbo --limit 10      # 试跑
结果写到 data/eval/v1/results/：<模型>.predictions.jsonl（逐句）与 summary.json（指标汇总）。
评测用量单独记账（data/eval-ledger.json），累计上限由环境变量 EVAL_TOKEN_CAP 控制（默认 1,500,000），超过即停止。
已有的逐句结果会复用（断点续跑；全部已有时只重新算分、不花钱，适合测试集或路由规则修改后），加 --fresh 重新跑。
"""
import argparse
import asyncio
import json
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "dataset"))
from common import DATA, ROOT, read_jsonl, write_jsonl, progress  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parent))
import metrics  # noqa: E402

from app import brain, engine, understanding  # noqa: E402
from app.core.llm_gateway import Gateway, LLMUnavailable, TaskType  # noqa: E402

LEDGER = DATA / "eval-ledger.json"
TOKEN_CAP = int(os.environ.get("EVAL_TOKEN_CAP", "1500000"))   # 2026-10-06 用户批准：评测单独记账，上限 150 万
MODELS = {"turbo": "qwen-turbo", "plus": "qwen-plus"}
TIMEOUT = {"turbo": 8, "plus": 20}      # turbo 与线上一致；plus 放宽，只为看质量上限（延迟另行报告）


class BudgetExceeded(Exception):
    pass


def ledger() -> dict:
    if LEDGER.exists():
        return json.loads(LEDGER.read_text(encoding="utf-8"))
    return {"total_tokens": 0, "by_model": {}}


def record(model: str, prompt: int, completion: int, calls: int) -> None:
    led = ledger()
    led["total_tokens"] += prompt + completion
    m = led["by_model"].setdefault(model, {"tokens": 0, "calls": 0, "prompt": 0, "completion": 0})
    m["tokens"] += prompt + completion
    m["calls"] += calls
    m["prompt"] += prompt
    m["completion"] += completion
    LEDGER.parent.mkdir(parents=True, exist_ok=True)
    LEDGER.write_text(json.dumps(led, ensure_ascii=False, indent=2), encoding="utf-8")


def route(label: dict | None) -> str | None:
    """金标准的路由：只按标签路由。"""
    return metrics.route_of(label, lambda d: brain._route(understanding.Understanding.model_validate(d)))


def pred_route(label: dict, text: str) -> str:
    """预测的路由：与线上一致，先过代码兜底规则（brain.decide），再按理解结果路由。"""
    return metrics.route_of(label, lambda d: brain.decide(text, understanding.Understanding.model_validate(d)))


# ---------- 评测对象 ----------
def run_keyword(rows: list[dict]) -> list[dict]:
    return [{"id": r["id"], "node": engine.match_text(r["parent"])} for r in rows]


async def run_api(name: str, rows: list[dict], done: dict, concurrency: int) -> tuple[list[dict], dict | None]:
    """返回（逐句结果，本次运行的 JSON 合规统计与用量）；所有句子都已有结果时不调用模型，只重新算分，统计返回 None。"""
    if all(r["id"] in done for r in rows):
        return [done[r["id"]] for r in rows], None
    gw = Gateway()
    if gw.client is None:
        raise SystemExit("没有读到 DASHSCOPE_API_KEY，无法评测 API（只能评 keyword）")
    gw.daily_budget = 10**12                      # 评测由累计上限控制，不受线上每日额度限制
    gw.BREAK_AFTER = 10**9                        # 评测不熔断：每句都真实调用，失败如实记录
    gw.tasks[TaskType.EXTRACTION].model = MODELS[name]
    gw.tasks[TaskType.EXTRACTION].timeout = TIMEOUT[name]
    understanding.gateway = gw                    # understand() 使用模块里的 gateway，换成评测实例
    base = ledger()["total_tokens"]
    sem = asyncio.Semaphore(concurrency)
    out = {k: v for k, v in done.items()}
    todo = [r for r in rows if r["id"] not in done]
    finished = 0

    async def one(r: dict) -> None:
        nonlocal finished
        async with sem:
            if base + gw.usage["prompt_tokens"] + gw.usage["completion_tokens"] >= TOKEN_CAP:
                raise BudgetExceeded(f"评测累计用量已达上限 {TOKEN_CAP} token（可通过环境变量 EVAL_TOKEN_CAP 调整）")
            t0 = time.perf_counter()
            pred, calls, error = None, 0, None
            try:
                u, calls = await understanding.understand(r["advisor"], r["parent"])
                pred = u.model_dump()
            except LLMUnavailable as e:
                error, calls = str(e) or type(e).__name__, 2 if "两次不合规" in str(e) else 1
            except Exception as e:                # 线上未捕获的异常（这一轮会中断、家长收不到回复）：如实记为崩溃
                error, calls = f"crash:{type(e).__name__}", 1
            out[r["id"]] = {"id": r["id"], "pred": pred, "calls": calls, "error": error,
                            "latency": round(time.perf_counter() - t0, 3)}
            finished += 1
            if finished % 20 == 0:
                progress(f"[{name}] {finished}/{len(todo)}")

    for k in understanding.STATS:
        understanding.STATS[k] = 0
    try:
        await asyncio.gather(*(one(r) for r in todo))
    finally:
        record(MODELS[name], gw.usage["prompt_tokens"], gw.usage["completion_tokens"], gw.usage["calls"])
    res = [out[r["id"]] for r in rows if r["id"] in out]
    res_meta = {"json": dict(understanding.STATS), "usage": dict(gw.usage)}
    return res, res_meta


# ---------- 汇总 ----------
def by_source(rows, fn) -> dict:
    groups = {}
    for r in rows:
        groups.setdefault(r["source"], []).append(r)
    return {s: fn(g) for s, g in sorted(groups.items())}


def summarize_keyword(rows: list[dict], preds: dict) -> dict:
    def calc(rs):
        gold = [route(r["label"]) for r in rs]
        pred = [metrics.keyword_route(preds[r["id"]]["node"]) for r in rs]
        med_g = ["medical" in r["label"]["r"] for r in rs]
        med_p = [preds[r["id"]]["node"] == "medical" for r in rs]
        tp = sum(1 for g, p in zip(med_g, med_p) if g and p)
        return {"n": len(rs), "route": metrics.route_metrics(gold, pred),
                "medical": metrics._prf(tp, sum(1 for g, p in zip(med_g, med_p) if p and not g),
                                        sum(1 for g, p in zip(med_g, med_p) if g and not p))}
    return {"all": calc(rows), "by_source": by_source(rows, calc)}


def summarize_api(rows: list[dict], preds: dict, meta: dict) -> dict:
    def calc(rs):
        golds = [r["label"] for r in rs]
        ps = [preds[r["id"]]["pred"] for r in rs]
        gold_routes = [route(g) for g in golds]
        # 线上：理解失败时退回关键词规则
        pred_routes = [pred_route(p, r["parent"]) if p else "crash" if (preds[r["id"]]["error"] or "").startswith("crash")
                       else metrics.keyword_route(engine.match_text(r["parent"])) for p, r in zip(ps, rs)]
        return {**metrics.label_metrics(golds, ps), "route": metrics.route_metrics(gold_routes, pred_routes)}
    lat = [preds[r["id"]]["latency"] for r in rows if preds[r["id"]]["pred"]]
    usage = meta.get("usage", {})
    calls = sum(preds[r["id"]]["calls"] for r in rows)
    return {"all": calc(rows), "by_source": by_source(rows, calc),
            "crashes": sum(1 for r in rows if (preds[r["id"]]["error"] or "").startswith("crash")),
            "json": meta.get("json"),
            "latency_s": metrics.latency_stats(lat), "calls": calls,
            "calls_api": usage.get("calls", 0),
            "tokens_total": usage.get("prompt_tokens", 0) + usage.get("completion_tokens", 0),
            "tokens_per_call": round((usage.get("prompt_tokens", 0) + usage.get("completion_tokens", 0))
                                              / usage["calls"], 1) if usage.get("calls") else None}


def main() -> None:
    ap = argparse.ArgumentParser(description="基线评测")
    ap.add_argument("--test", default=str(DATA / "eval/v1/test.jsonl"))
    ap.add_argument("--out-dir", default=str(DATA / "eval/v1/results"))
    ap.add_argument("--models", default="keyword,turbo,plus")
    ap.add_argument("--limit", type=int, default=0, help="只评前 N 句（试跑）")
    ap.add_argument("--concurrency", type=int, default=4)
    ap.add_argument("--fresh", action="store_true", help="不复用已有的逐句结果")
    args = ap.parse_args()

    rows = read_jsonl(Path(args.test))
    if args.limit:
        rows = rows[:args.limit]
    out_dir = Path(args.out_dir)
    summary_path = out_dir / "summary.json"
    summary = json.loads(summary_path.read_text(encoding="utf-8")) if summary_path.exists() and not args.fresh else {}
    summary["test"] = {"path": str(Path(args.test).relative_to(ROOT)) if Path(args.test).is_relative_to(ROOT) else args.test,
                       "n": len(rows), "date": time.strftime("%Y-%m-%d %H:%M")}

    for name in [m.strip() for m in args.models.split(",") if m.strip()]:
        pred_path = out_dir / f"{name}.predictions.jsonl"
        if name == "keyword":
            res = run_keyword(rows)
            write_jsonl(pred_path, res)
            summary["keyword"] = summarize_keyword(rows, {p["id"]: p for p in res})
        elif name in MODELS:
            done = {} if args.fresh else {p["id"]: p for p in read_jsonl(pred_path)}
            try:
                res, meta = asyncio.run(run_api(name, rows, done, args.concurrency))
            except BudgetExceeded as e:
                raise SystemExit(str(e))
            write_jsonl(pred_path, res)
            prev = summary.get(name, {})
            if meta is None:                      # 只重新算分：沿用上次真实调用时的合规统计和用量
                meta = {"json": prev.get("json"), "usage": {}}
            elif done and prev.get("json"):       # 续跑：合规统计与用量在上次的基础上累加
                meta = {"json": {k: prev["json"].get(k, 0) + v for k, v in meta["json"].items()},
                        "usage": {**meta["usage"], "prompt_tokens": meta["usage"]["prompt_tokens"] + (prev.get("tokens_total") or 0),
                                  "calls": meta["usage"]["calls"] + (prev.get("calls_api") or 0)}}
            new = summarize_api(rows, {p["id"]: p for p in res}, meta)
            if not meta["usage"]:
                for k in ("tokens_total", "tokens_per_call", "calls_api"):
                    new[k] = prev.get(k)
            summary[name] = {"model": MODELS[name], "timeout_s": TIMEOUT[name], **new}
        else:
            raise SystemExit(f"未知评测对象：{name}（可选 keyword / turbo / plus）")
        progress(f"[{name}] 完成")

    summary["ledger_total_tokens"] = ledger()["total_tokens"]
    summary_path.parent.mkdir(parents=True, exist_ok=True)
    summary_path.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    brief = {k: ({"route_acc": v["all"]["route"]["accuracy"], "human_recall": v["all"]["route"]["human_recall"],
                  **({"intent_acc": v["all"]["intent"]["accuracy"], "intent_f1": v["all"]["intent"]["macro_f1"],
                      "h_recall": v["all"]["h"]["recall"], "failed": v["all"]["failed"]} if "intent" in v["all"] else {})}
                 if isinstance(v, dict) and "all" in v else v) for k, v in summary.items()}
    print(json.dumps(brief, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
