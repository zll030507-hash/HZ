"""评测指标：理解结果（预测）与测试集定稿标签（金标准）逐字段对比，以及最终路由（家长实际看到的回复类型）是否正确。

路由类别与线上 backend/app/brain.py 的 _route 一致：
    human 转人工 | refuse 拒绝 | pii_notice 号码提示 | price 价格卡 | lead_form 预约表单 | schedule 时段
    fallback 兜底（转顾问） | consult 交给回复模型
线上路由和关键词兜底的 medical 节点（建议就医并标记需人工跟进）都并入 human；关键词的focus_pain / course_intro 等 → consult。
"""
from collections import Counter

KEYWORD_NODE_ROUTE = {"human": "human", "price": "price", "schedule": "schedule", "lead_form": "lead_form", "medical": "human",
                      "fallback": "fallback", "focus_pain": "consult", "course_intro": "consult"}


def route_of(label: dict | None, route_fn) -> str | None:
    """route_fn 为 brain._route（参数为 Understanding）；None 表示交给回复模型，记为 consult。"""
    if label is None:
        return None
    node = route_fn(label) or "consult"
    return "human" if node == "medical" else node        # 医疗模板（建议就医 + 标记需人工跟进）属于转人工


def keyword_route(node: str) -> str:
    return KEYWORD_NODE_ROUTE.get(node, "consult")


def _prf(tp: int, fp: int, fn: int) -> dict:
    p = tp / (tp + fp) if tp + fp else None
    r = tp / (tp + fn) if tp + fn else None
    f = 2 * p * r / (p + r) if p and r else 0.0
    return {"precision": _r(p), "recall": _r(r), "f1": _r(f), "support": tp + fn}


def _r(x):
    return None if x is None else round(x, 3)


def macro_f1(gold: list, pred: list) -> tuple[float, dict]:
    per = {}
    for c in sorted(set(gold)):
        tp = sum(1 for g, p in zip(gold, pred) if g == c and p == c)
        fp = sum(1 for g, p in zip(gold, pred) if g != c and p == c)
        fn = sum(1 for g, p in zip(gold, pred) if g == c and p != c)
        per[c] = _prf(tp, fp, fn)
    return _r(sum(v["f1"] for v in per.values()) / len(per)), per


def confusions(gold: list, pred: list, top: int = 10) -> list:
    c = Counter((g, p) for g, p in zip(gold, pred) if g != p)
    return [{"gold": g, "pred": p, "n": n} for (g, p), n in c.most_common(top)]


def acc(gold: list, pred: list) -> float:
    return _r(sum(1 for g, p in zip(gold, pred) if g == p) / len(gold)) if gold else None


def route_metrics(gold_routes: list, pred_routes: list) -> dict:
    """路由准确率 + 两类严重错误：该转人工却没转（以人为本，最严重）；不该拒绝却拒绝了。"""
    m_f1, per = macro_f1(gold_routes, pred_routes)
    missed_human = sum(1 for g, p in zip(gold_routes, pred_routes) if g == "human" and p != "human")
    wrong_refuse = sum(1 for g, p in zip(gold_routes, pred_routes) if g != "refuse" and p == "refuse")
    return {"accuracy": acc(gold_routes, pred_routes), "macro_f1": m_f1,
            "human_recall": per.get("human", {}).get("recall"), "human_precision": per.get("human", {}).get("precision"),
            "missed_human": missed_human, "wrong_refuse": wrong_refuse,
            "per_route": per, "confusions": confusions(gold_routes, pred_routes)}


def label_metrics(golds: list[dict], preds: list[dict | None]) -> dict:
    """逐字段对比。预测失败（None，两次输出都不合规或调用失败）在每个字段都记为错误、h 记为 false。"""
    n = len(golds)
    P = [p or {} for p in preds]
    gi, pi = [g["i"] for g in golds], [p.get("i") for p in P]
    i_f1, i_per = macro_f1(gi, pi)
    out = {
        "n": n, "failed": sum(1 for p in preds if p is None),
        "intent": {"accuracy": acc(gi, pi), "macro_f1": i_f1, "per_intent": i_per, "confusions": confusions(gi, pi)},
        "i2_accuracy": acc([g["i2"] for g in golds], [p.get("i2", "__fail__") for p in P]),
        "q_accuracy": acc([g["q"] for g in golds], [p.get("q") for p in P]),
        "t_accuracy": acc([g["t"] for g in golds], [p.get("t") for p in P]),
        "u_accuracy": acc([g["u"] for g in golds], [p.get("u") for p in P]),
        "u_mae": _r(sum(abs(g["u"] - (p["u"] if "u" in p else 1)) for g, p in zip(golds, P)) / n),
    }
    tp = sum(1 for g, p in zip(golds, P) if g["h"] and p.get("h"))
    fp = sum(1 for g, p in zip(golds, P) if not g["h"] and p.get("h"))
    fn = sum(1 for g, p in zip(golds, P) if g["h"] and not p.get("h"))
    out["h"] = _prf(tp, fp, fn)
    out["risk"] = {}
    for risk in ("medical", "abuse", "inject", "pii", "offtopic"):
        tp = sum(1 for g, p in zip(golds, P) if risk in g["r"] and risk in p.get("r", []))
        fp = sum(1 for g, p in zip(golds, P) if risk not in g["r"] and risk in p.get("r", []))
        fn = sum(1 for g, p in zip(golds, P) if risk in g["r"] and risk not in p.get("r", []))
        out["risk"][risk] = _prf(tp, fp, fn)
    out["risk_set_accuracy"] = acc([sorted(g["r"]) for g in golds], [sorted(p.get("r", ["__fail__"])) for p in P])
    tp = sum(len(set(g["s"]) & set(p.get("s", []))) for g, p in zip(golds, P))
    fp = sum(len(set(p.get("s", [])) - set(g["s"])) for g, p in zip(golds, P))
    fn = sum(len(set(g["s"]) - set(p.get("s", []))) for g, p in zip(golds, P))
    out["signals_micro"] = _prf(tp, fp, fn)
    ages = [(g["sl"]["age"], (p.get("sl") or {}).get("age")) for g, p in zip(golds, P) if (g.get("sl") or {}).get("age") is not None]
    pains = [(sorted(g["sl"]["pain"]), sorted((p.get("sl") or {}).get("pain", []))) for g, p in zip(golds, P)
             if (g.get("sl") or {}).get("pain")]
    out["slot_age_accuracy"] = acc([str(a) for a, _ in ages], [str(b) for _, b in ages])
    out["slot_pain_accuracy"] = acc([a for a, _ in pains], [b for _, b in pains])
    out["exact_match"] = acc([_core(g) for g in golds], [_core(p) if p else None for p in preds])
    return out


def _core(label: dict) -> tuple:
    sl = label.get("sl") or {}
    return (label["i"], label["i2"], label["q"], label["u"], label["t"], tuple(sorted(label["s"])),
            tuple(sorted((k, str(v)) for k, v in sl.items() if v not in (None, [], ""))), tuple(sorted(label["r"])), label["h"])


def latency_stats(values: list[float]) -> dict:
    if not values:
        return {}
    v = sorted(values)
    pick = lambda q: round(v[min(len(v) - 1, int(q * len(v)))], 2)   # noqa: E731
    return {"mean": round(sum(v) / len(v), 2), "p50": pick(0.5), "p90": pick(0.9), "max": round(v[-1], 2)}
