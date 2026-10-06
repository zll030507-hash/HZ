"""切分训练集 / 验证集，并转成 ms-swift 的 messages 格式。

用法：
    backend/.venv/Scripts/python scripts/dataset/split.py --in data/synthetic/v1/clean.jsonl \
        --out-dir data/sft/v1 --val 400 [--exclude data/eval/v1/test.jsonl]
- 按意图分层抽取验证集
- --exclude：与测试集近似重复的句子不进入训练 / 验证集（防止"考题出现在课本里"）
- 训练用的 system 提示词很短：格式由数据教会模型，推理时也只发这一句，这正是小模型省 token 的地方
"""
import argparse
import json
import random
from collections import defaultdict
from pathlib import Path

from common import label_text, read_jsonl, write_jsonl
from validate import NEAR_DUP, grams

TRAIN_SYSTEM = "你是少儿体能与专注力培训机构的对话理解模块。根据顾问上一句和家长这一句，按 v1 规范只输出一行 JSON。"


def to_messages(r: dict) -> dict:
    return {"messages": [
        {"role": "system", "content": TRAIN_SYSTEM},
        {"role": "user", "content": f"顾问上一句：{r['advisor']}\n家长这一句：{r['parent']}"},
        {"role": "assistant", "content": label_text(r["label"])},
    ], "id": r["id"]}


def near_dup_of_any(text: str, pool: list[set]) -> bool:
    g = grams(text)
    return any(len(g & og) / len(g | og) >= NEAR_DUP for og in pool)


def split(rows: list[dict], val_size: int, exclude: list[dict], seed: int = 7) -> tuple[list, list, int]:
    pool = [grams(r["parent"]) for r in exclude]
    kept = [r for r in rows if not near_dup_of_any(r["parent"], pool)] if pool else rows
    removed = len(rows) - len(kept)
    by_intent = defaultdict(list)
    for r in kept:
        by_intent[r["label"]["i"]].append(r)
    rng = random.Random(seed)
    train, val = [], []
    for group in by_intent.values():
        rng.shuffle(group)
        k = round(len(group) * val_size / max(1, len(kept)))
        val += group[:k]
        train += group[k:]
    rng.shuffle(train)
    rng.shuffle(val)
    return train, val, removed


def main() -> None:
    ap = argparse.ArgumentParser(description="切分训练 / 验证集并转成 ms-swift 格式")
    ap.add_argument("--in", dest="inp", required=True)
    ap.add_argument("--out-dir", required=True)
    ap.add_argument("--val", type=int, default=400)
    ap.add_argument("--exclude", default=None)
    args = ap.parse_args()
    rows = read_jsonl(Path(args.inp))
    exclude = read_jsonl(Path(args.exclude)) if args.exclude else []
    train, val, removed = split(rows, args.val, exclude)
    out = Path(args.out_dir)
    write_jsonl(out / "train.jsonl", map(to_messages, train))
    write_jsonl(out / "val.jsonl", map(to_messages, val))
    print(json.dumps({"train": len(train), "val": len(val), "removed_as_test_overlap": removed, "out": str(out)},
                     ensure_ascii=False))


if __name__ == "__main__":
    main()
