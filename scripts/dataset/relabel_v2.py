"""按规范 v2 的确定性规则修正已标注数据（不调用模型、不花钱），保留原标签以便追溯。

用法（在 newhackersong/ 目录下）：
    backend/.venv/Scripts/python scripts/dataset/relabel_v2.py --in data/synthetic/v1/clean.jsonl --out data/synthetic/v1/clean_v2.jsonl
之后用 split.py 切分到 data/sft/v2。每条输出带 label_v1（原标签）与 v2_changes（改了什么）。
"""
import argparse
import json
from collections import Counter
from pathlib import Path

from common import Understanding, canonical, read_jsonl, write_jsonl
from rules_v2 import apply_v2, venting_fix


def main() -> None:
    ap = argparse.ArgumentParser(description="按规范 v2 规则修正标签")
    ap.add_argument("--in", dest="inp", required=True)
    ap.add_argument("--out", required=True)
    args = ap.parse_args()
    rows, stats = [], Counter()
    for r in read_jsonl(Path(args.inp)):
        new, changes = apply_v2(r["label"])
        new, more = venting_fix(new, r["parent"])
        changes += more
        new = canonical(Understanding.model_validate(new))
        rows.append({**r, "label": new, "label_v1": r["label"], "v2_changes": changes})
        stats["改动的样本"] += bool(changes)
        for c in changes:
            stats[c] += 1
    write_jsonl(Path(args.out), rows)
    print(json.dumps({"total": len(rows), **stats}, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
