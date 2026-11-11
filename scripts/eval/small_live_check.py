"""小模型接入实测（本机 → cpolar → Notebook 上的 vLLM）：准确率、端到端延迟、降级演练、真实后端对话。

需要的环境变量（Windows 用户环境变量，脚本不打印任何地址和密钥）：
    SMALL_MODEL_URL  小模型服务地址（cpolar 公网地址 + /v1）
    SMALL_MODEL_KEY  小模型服务访问密钥
    DASHSCOPE_API_KEY  千问 API（降级演练和对话测试用，调用次数很少）
用法（在 newhackersong/ 目录下，PowerShell）：
    $env:SMALL_MODEL_URL = [Environment]::GetEnvironmentVariable('SMALL_MODEL_URL','User')   # 另两个同理
    backend/.venv/Scripts/python scripts/eval/small_live_check.py
输出：data/eval/v1/results/live_check.json，并把测试集结果以 exp04_live 并入 summary.json
本地推理服务（端云协同，llama.cpp）：--tag exp04_local --model-desc "…" --skip-drills --skip-ws，
结果另存为 <tag>.check.json，不覆盖云端实测
"""
import os
import tempfile

os.environ["EDU_DB_PATH"] = os.path.join(tempfile.mkdtemp(prefix="eduvision-live-"), "edu_business.db")   # 对话测试用临时库

import argparse  # noqa: E402
import asyncio  # noqa: E402
import json  # noqa: E402
import time  # noqa: E402
from pathlib import Path  # noqa: E402

import baseline  # noqa: E402
from baseline import DATA, read_jsonl, summarize_api  # noqa: E402

from app import engine, understanding  # noqa: E402
from app.core import llm_gateway  # noqa: E402
from app.core.llm_gateway import LLMUnavailable  # noqa: E402

STATS = understanding.STATS


def snap() -> dict:
    return dict(STATS)


def fresh_clients() -> None:
    """每个阶段各在自己的事件循环里运行（asyncio.run / TestClient），连接池不能跨循环复用，所以每阶段前重建连接。
    线上 uvicorn 只有一个事件循环，不受影响。只替换连接对象，不改网关的配置和统计。"""
    real, new = understanding.gateway, llm_gateway.Gateway()
    real.client, real.small_client = new.client, new.small_client


def path_of(before: dict) -> str:
    if STATS["small_strict"] + STATS["small_repaired"] > before["small_strict"] + before["small_repaired"]:
        return "small"
    if STATS["small_fallback"] > before["small_fallback"]:
        return "fallback_api"
    return "api"


async def run_test_set(rows: list[dict], max_fallback: int) -> tuple[dict, dict]:
    preds, paths, lat_small = {}, {"small": 0, "fallback_api": 0, "api": 0, "failed": 0}, []
    for n, r in enumerate(rows, 1):
        before, t0 = snap(), time.perf_counter()
        pred, error = None, None
        try:
            u, _ = await understanding.understand(r["advisor"], r["parent"])
            pred = u.model_dump()
            p = path_of(before)
        except LLMUnavailable as e:
            error, p = str(e), "failed"
        dt = time.perf_counter() - t0
        paths[p] += 1
        if p == "small":
            lat_small.append(dt)
        preds[r["id"]] = {"id": r["id"], "pred": pred, "calls": 1, "error": error, "latency": round(dt, 3), "path": p}
        if paths["fallback_api"] + paths["failed"] > max_fallback:
            raise SystemExit(f"退回千问 / 失败已超过 {max_fallback} 次（第 {n} 句），停止实测以免产生费用。"
                             f"请检查 Notebook 上的服务和 cpolar 隧道。路径统计：{paths}")
        if n % 50 == 0:
            baseline.progress(f"测试集 {n}/{len(rows)}，路径 {paths}")
    return preds, {"paths": paths, "latency_small_s": baseline.metrics.latency_stats(lat_small)}


async def timed(text: str) -> dict:
    before, t0 = snap(), time.perf_counter()
    try:
        u, _ = await understanding.understand("（欢迎语）", text)
        res = {"intent": u.i, "path": path_of(before)}
    except LLMUnavailable as e:
        res = {"path": "unavailable", "error": str(e), "keyword_node": engine.match_text(text)}
    return {**res, "latency_s": round(time.perf_counter() - t0, 3)}


async def drills() -> dict:
    real = understanding.gateway
    out = {}
    # 1. 小模型超时（把超时临时调到 1 毫秒）→ 退回千问
    real.small_timeout, saved = 0.001, real.small_timeout
    out["timeout"] = await timed("一节课多少钱")
    real.small_timeout, real.small_failures = saved, 0
    # 2. 小模型地址错误（隧道断了）→ 退回千问；连续 3 次失败后熔断，第 4 句不再尝试小模型
    url = os.environ["SMALL_MODEL_URL"]
    os.environ["SMALL_MODEL_URL"] = "http://127.0.0.1:9/v1"
    bad = llm_gateway.Gateway()
    os.environ["SMALL_MODEL_URL"] = url
    bad.daily_budget = real.daily_budget
    understanding.gateway = bad
    out["bad_url"] = [await timed(t) for t in ("孩子上课坐不住", "周末有课吗", "你们在哪个校区", "老师是什么资质")]
    out["bad_url_breaker"] = bad.small_status()["reason"]
    # 3. 小模型和千问都不可用 → 调用方用关键词规则
    bad.client = None
    out["both_down"] = await timed("一节课多少钱")
    understanding.gateway = real
    return out


def ws_dialog() -> list[dict]:
    """真实后端（临时数据库）+ WebSocket：家长发 3 句话，记录回复耗时和理解走的路径。"""
    from fastapi.testclient import TestClient
    from app.main import app
    texts = ["孩子8岁，上课总是坐不住", "一节课多少钱", "我想找人工顾问聊聊"]
    res = []
    with TestClient(app) as client, client.websocket_connect("/ws/app?room=Q7RK&role=parent") as ws:
        for t in texts:
            before, t0 = snap(), time.perf_counter()
            ws.send_json({"type": "parent.text", "text": t})
            while True:
                m = ws.receive_json()
                if m.get("type") == "advisor.reply":
                    break
            res.append({"text": t, "reply_s": round(time.perf_counter() - t0, 2), "path": path_of(before),
                        "reply_len": len(m.get("text", "")), "card": m.get("card")})
    return res


def main() -> None:
    ap = argparse.ArgumentParser(description="小模型接入实测")
    ap.add_argument("--max-fallback", type=int, default=5)
    ap.add_argument("--skip-ws", action="store_true")
    ap.add_argument("--skip-drills", action="store_true", help="跳过降级演练（不调用千问）")
    ap.add_argument("--tag", default="exp04_live", help="结果在 summary.json 中的名字")
    ap.add_argument("--model-desc", default="exp04（vLLM + suffix，经 cpolar）")
    args = ap.parse_args()
    for k in ("SMALL_MODEL_URL", "SMALL_MODEL_KEY"):
        if not os.environ.get(k):
            raise SystemExit(f"没有读到环境变量 {k}")
    gw = understanding.gateway
    if not gw.small_ready():
        raise SystemExit(f"小模型通道不可用：{gw.small_status()['reason']}")
    gw.daily_budget = max(gw.daily_budget, 200_000)
    rows = read_jsonl(DATA / "eval/v1/test.jsonl")

    print("1/3 测试集（300 句，逐句，与线上一致）…")
    fresh_clients()
    preds, info = asyncio.run(run_test_set(rows, args.max_fallback))
    summary_path = DATA / "eval/v1/results/summary.json"
    summary = json.loads(summary_path.read_text(encoding="utf-8"))
    result = summarize_api(rows, preds, {"json": {k: STATS[k] for k in ("small_strict", "small_repaired", "small_fallback")},
                                         "usage": {}})
    result["latency_s"] = info["latency_small_s"]
    for k in ("calls_api", "tokens_total", "tokens_per_call"):
        result.pop(k, None)
    summary[args.tag] = {"model": args.model_desc, "paths": info["paths"], **result}
    summary_path.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    Path(DATA / f"eval/v1/results/{args.tag}.predictions.jsonl").write_text(
        "".join(json.dumps(p, ensure_ascii=False) + "\n" for p in preds.values()), encoding="utf-8")

    print("2/3 降级演练…")
    fresh_clients()
    dr = {} if args.skip_drills else asyncio.run(drills())
    print("3/3 真实后端对话…")
    fresh_clients()
    dialog = [] if args.skip_ws else ws_dialog()

    a = result["all"]
    report = {
        "date": time.strftime("%Y-%m-%d %H:%M"),
        "test_set": {"paths": info["paths"], "latency_small_end_to_end_s": info["latency_small_s"],
                     "route_acc": a["route"]["accuracy"], "human_recall": a["route"]["human_recall"],
                     "missed_human": a["route"]["missed_human"], "wrong_refuse": a["route"]["wrong_refuse"],
                     "intent_acc": a["intent"]["accuracy"], "json": result["json"]},
        "drills": dr, "dialog": dialog,
        "gateway": {"small_usage": gw.small_status()["usage"], "api_usage": gw.status()["usage"]},
    }
    out_name = "live_check.json" if args.tag == "exp04_live" else f"{args.tag}.check.json"
    (DATA / "eval/v1/results" / out_name).write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
