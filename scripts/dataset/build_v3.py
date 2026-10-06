"""数据 v3：在 v2.1 的基础上补充手写样本、修正个别错标，并套用规范 v2.2（不调用模型、不花钱）。

用法（在 newhackersong/ 目录下）：
    backend/.venv/Scripts/python scripts/dataset/build_v3.py
    backend/.venv/Scripts/python scripts/dataset/split.py --in data/synthetic/v3/clean_v3.jsonl --out-dir data/sft/v3 --val 400 --exclude data/eval/v1/test.jsonl
输入：data/synthetic/v1/clean_v2.jsonl（v2.1）、data/synthetic/v3/manual_v3.jsonl（手写 68 条，仅用于训练数据生成）
输出：data/synthetic/v3/clean_v3.jsonl，每条带 v3_changes 说明改了什么
数据 v4（exp04）：加 --no-manual --out data/synthetic/v4/clean_v4.jsonl，只做规则修正、不加手写样本（exp03 的手写样本矫枉过正）。
注意：手写样本是在看过 exp01 的测试集错例之后有针对性编写的（与测试集完全相同的句子由 split.py 排除），
exp03 在这几类句子（明确要人工、短句不满、孩子安全）上的测试集提升偏乐观。
"""
import argparse
import json
from collections import Counter
from pathlib import Path

from common import DATA, Understanding, canonical, read_jsonl, write_jsonl
from rules_v2 import apply_v2, question_type_fix, venting_fix
from validate import NEAR_DUP, grams

# 逐条修正（exp01 错例分析时发现的错标）
FIXES = {
    "S0326-07": ({"r": []}, "真心要找主管（系统卡顿的不满），不是越权指令"),
}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--no-manual", action="store_true", help="不加手写样本（数据 v4：只做规则修正）")
    ap.add_argument("--out", default=str(DATA / "synthetic/v3/clean_v3.jsonl"))
    args = ap.parse_args()
    base = read_jsonl(DATA / "synthetic/v1/clean_v2.jsonl")
    manual = [] if args.no_manual else read_jsonl(DATA / "synthetic/v3/manual_v3.jsonl")
    pool = [grams(r["parent"]) for r in base]
    rows, stats = [], Counter()
    for r in base + manual:
        is_manual = r.get("source") == "manual_v3"
        if is_manual:                                      # 手写句与已有句子近似重复的不加入
            g = grams(r["parent"])
            if any(len(g & o) / len(g | o) >= NEAR_DUP for o in pool):
                stats["手写句近似重复，跳过"] += 1
                continue
        label, changes = dict(r["label"]), []
        if r["id"] in FIXES:
            patch, why = FIXES[r["id"]]
            label = {**label, **patch}
            changes.append(f"逐条修正：{why}")
        label, c = apply_v2(label)
        changes += c
        if not is_manual:                                  # 手写样本逐条标注过，不套用基于关键词的启发式规则
            label, c = venting_fix(label, r["parent"])
            changes += c
        label, c = question_type_fix(label, r["parent"])
        changes += c
        label = canonical(Understanding.model_validate(label))
        rows.append({**r, "label": label, "label_v2": r["label"], "v3_changes": changes})
        stats["手写" if is_manual else "原有"] += 1
        stats["有改动"] += bool(changes) and not is_manual
        for x in changes:
            stats[x.split("：")[0]] += 1
    write_jsonl(Path(args.out), rows)
    print(json.dumps({"total": len(rows), **stats}, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
