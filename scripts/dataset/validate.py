"""质量过滤与统计：格式、去重（含近似重复）、隐私、长度，并对照覆盖清单统计每个类别的数量。

用法：
    backend/.venv/Scripts/python scripts/dataset/validate.py --in data/synthetic/pilot/labeled.jsonl \
        --out data/synthetic/pilot/clean.jsonl --report data/synthetic/pilot/report.json [--scale 1.0]
- 只保留 status=accepted 的样本；conflict 写入 *_review.jsonl 供人工判断
- --scale：覆盖目标按比例缩放（试跑 200 条时用 0.05 左右）
"""
import argparse
import json
import re
from collections import Counter
from pathlib import Path

from pydantic import ValidationError

from common import Understanding, read_jsonl, write_jsonl

PHONE = re.compile(r"(?<!\d)1[3-9]\d[\s-]?\d{4}[\s-]?\d{4}(?!\d)")
ID_CARD = re.compile(r"(?<![0-9Xx])\d{17}[0-9Xx](?![0-9Xx])")
NEAR_DUP = 0.8                                     # 字符三元组 Jaccard 相似度阈值

# 覆盖目标（正式规模约 5,000 条时的最低数量），见阶段 ② 方案
TARGETS = {
    "intent": {"*": 250},
    "multi_intent": 400,
    "urgency": {"*": 300},
    "tone": {"*": 300},
    "signal": {"*": 150},
    "risk": {"*": 150},
    "human": 300,
}


def fake_phone(m: re.Match) -> str:
    """号码一律改成明显的假号码（中间四位 0000），避免碰巧是真实号码。"""
    digits = re.sub(r"\D", "", m.group(0))
    return digits[:3] + "0000" + digits[7:] if "0000" not in digits else m.group(0)


def grams(text: str) -> set[str]:
    t = re.sub(r"\s+", "", text)
    return {t[i:i + 3] for i in range(max(1, len(t) - 2))}


def filter_rows(rows: list[dict]) -> tuple[list[dict], list[dict], Counter]:
    keep, review, reasons = [], [], Counter()
    seen: dict[str, list[tuple[set, str]]] = {}
    for r in rows:
        if r.get("status") != "accepted":
            reasons[r.get("status", "unknown")] += 1
            if r.get("status") == "conflict":
                review.append(r)
            continue
        text = r["parent"].strip()
        if ID_CARD.search(text):
            reasons["含身份证号格式"] += 1
            continue
        text = PHONE.sub(fake_phone, text)
        if not 1 <= len(text) <= 200:
            reasons["长度不合规"] += 1
            continue
        try:
            Understanding.model_validate(r["label"])
        except ValidationError:
            reasons["标签不合规"] += 1
            continue
        key = re.sub(r"[\s，。！？、,.!?~～]", "", text)
        g = grams(key)
        bucket = seen.setdefault(r["label"]["i"], [])
        if any(k == key or len(g & og) / len(g | og) >= NEAR_DUP for og, k in bucket):
            reasons["重复或近似重复"] += 1
            continue
        bucket.append((g, key))
        keep.append({**r, "parent": text})
    return keep, review, reasons


def coverage(rows: list[dict], scale: float = 1.0) -> dict:
    labels = [r["label"] for r in rows]
    from app.understanding import Intent, Risk, Signal, Tone  # noqa: E402  common 已加入路径
    from typing import get_args

    def check(counter: Counter, values, target) -> dict:
        need = max(1, round(target * scale))
        return {str(v): {"count": counter.get(v, 0), "target": need, "ok": counter.get(v, 0) >= need} for v in values}

    out = {
        "total": len(labels),
        "intent": check(Counter(x["i"] for x in labels), get_args(Intent), TARGETS["intent"]["*"]),
        "urgency": check(Counter(x["u"] for x in labels), range(4), TARGETS["urgency"]["*"]),
        "tone": check(Counter(x["t"] for x in labels), get_args(Tone), TARGETS["tone"]["*"]),
        "signal": check(Counter(s for x in labels for s in x["s"]), get_args(Signal), TARGETS["signal"]["*"]),
        "risk": check(Counter(s for x in labels for s in x["r"]), get_args(Risk), TARGETS["risk"]["*"]),
    }
    for key, count in (("multi_intent", sum(1 for x in labels if x["i2"])), ("human", sum(1 for x in labels if x["h"]))):
        need = max(1, round(TARGETS[key] * scale))
        out[key] = {"count": count, "target": need, "ok": count >= need}
    out["missing"] = [f"{dim}:{v}" for dim in ("intent", "urgency", "tone", "signal", "risk")
                      for v, c in out[dim].items() if not c["ok"]] + \
                     [k for k in ("multi_intent", "human") if not out[k]["ok"]]
    return out


def main() -> None:
    ap = argparse.ArgumentParser(description="质量过滤与覆盖统计")
    ap.add_argument("--in", dest="inp", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--report", required=True)
    ap.add_argument("--scale", type=float, default=1.0)
    args = ap.parse_args()
    rows = read_jsonl(Path(args.inp))
    keep, review, reasons = filter_rows(rows)
    out = Path(args.out)
    write_jsonl(out, keep)
    write_jsonl(out.with_name(out.stem + "_review.jsonl"), review)
    report = {"input": len(rows), "kept": len(keep), "to_review": len(review), "dropped": dict(reasons),
              "coverage": coverage(keep, args.scale)}
    Path(args.report).write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({k: report[k] for k in ("input", "kept", "to_review", "dropped")} |
                     {"missing": report["coverage"]["missing"]}, ensure_ascii=False))


if __name__ == "__main__":
    main()
