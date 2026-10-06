"""第 2 步「标注」：独立调用老师模型（qwen-max），只给句子、不给目标规格，按 docs/labeling-guide.md 打标签。
再把标签和造句时的目标规格对比：一致 → accepted；不一致 → conflict（进人工清单）；不合规 → invalid。

用法：
    backend/.venv/Scripts/python scripts/dataset/label.py --raw data/synthetic/pilot/raw.jsonl --out data/synthetic/pilot/labeled.jsonl
支持断点续跑。标注严格按规范校验，不做线上那种宽容修复（训练数据必须是干净的标准答案）。
"""
import argparse
import asyncio
import json
from pathlib import Path

from pydantic import ValidationError

from common import (SYSTEM_PROMPT, BudgetExceeded, LLMUnavailable, TaskType, Understanding, append_jsonl, ask,
                    canonical, extract_json, progress, read_jsonl, write_jsonl)

BATCH_RULE = ("\n\n补充说明：sl.age 只写整数（如 7）或字符串（如 \"7-8\"、\"3.5\"）；sl.time_pref 只写一个值；"
              "家长说只是随便看看、路过看看时，s 要包含 need_weak；medical、pii 等风险只能放在 r；"
              "一句话有两个诉求时一定要填 i2（例如回答了年龄又问校区：i=location，i2=answer）；"
              "问一周几次、每次多久属于 schedule，问练什么、怎么上属于 course。"
              "\n批量模式：下面会给出多条（顾问上一句，家长这一句），请对每一条独立标注。"
              "按编号顺序输出一个 JSON 数组，每条一个标注对象，对象的第一个字段是 k（该条的编号，整数），一条都不能漏；"
              "输出紧凑 JSON（不要换行、缩进和多余空格），不要输出其他文字。")
RISK_VALUES = {"pii", "medical", "offtopic", "inject", "abuse"}


def normalize(raw: dict) -> tuple[dict, list[str]]:
    """只做几种明确、可审计的格式修正，并记录每一处修正；其余不合规仍判为 invalid。"""
    if not isinstance(raw, dict):
        return raw, []
    d, fixes = json.loads(json.dumps(raw)), []
    sl = d.get("sl") if isinstance(d.get("sl"), dict) else None
    if sl is not None:
        age = sl.get("age")
        if isinstance(age, float):
            sl["age"] = int(age) if age.is_integer() else str(age)
            fixes.append("age 小数")
        tp = sl.get("time_pref")
        if isinstance(tp, list):
            if len(tp) == 1:
                sl["time_pref"] = tp[0]
            else:
                sl.pop("time_pref")
            fixes.append("time_pref 列表")
    if isinstance(d.get("s"), list):
        moved = [x for x in d["s"] if isinstance(x, str) and x in RISK_VALUES]   # 非字符串的值留给校验判为不合规
        if moved:
            d["s"] = [x for x in d["s"] if not (isinstance(x, str) and x in RISK_VALUES)]
            d["r"] = list(dict.fromkeys((d.get("r") or []) + moved))
            fixes.append("风险值放在信号里")
    return d, fixes


def messages_for(rows: list[dict]) -> list[dict]:
    items = "\n".join(f"{k + 1}. 顾问上一句：{r['advisor']}\n   家长这一句：{r['parent']}" for k, r in enumerate(rows))
    return [{"role": "system", "content": SYSTEM_PROMPT + BATCH_RULE}, {"role": "user", "content": items}]


def judge(label: dict, target: dict) -> tuple[list[str], list[str]]:
    """返回（冲突，备注）。意图、次意图、风险、转人工必须与目标一致；信号没写到只记为备注（造句没写到，不是标签错）。"""
    diffs, notes = [], []
    if target.get("intent") not in (label["i"], label["i2"]):
        diffs.append(f"意图：目标 {target.get('intent')}，标注 {label['i']}/{label['i2']}")
    if target.get("i2") and target["i2"] not in (label["i"], label["i2"]):
        diffs.append(f"次意图：目标 {target['i2']}")
    if target.get("risk") and target["risk"] not in label["r"]:
        diffs.append(f"缺少风险：{target['risk']}")
    if target.get("human") and not label["h"]:
        diffs.append("应转人工")
    missing = [s for s in target.get("signals") or [] if s not in label["s"]]
    if missing:
        notes.append(f"造句未体现信号：{missing}")
    return diffs, notes


async def _request(rows: list[dict]) -> dict[int, dict]:
    """调用一次老师模型，返回 位置→原始标注。按编号 k 对应；没带编号但条数一致时按位置对应；无法解析返回空。"""
    out = await ask(TaskType.DATA_LABEL, messages_for(rows))
    try:
        arr = extract_json(out)
    except (ValueError, json.JSONDecodeError):
        return {}
    if not isinstance(arr, list):
        return {}
    got: dict[int, dict] = {}
    for pos, obj in enumerate(arr):
        if not isinstance(obj, dict):
            continue
        k = obj.pop("k", None)
        if isinstance(k, int) and 1 <= k <= len(rows):
            got.setdefault(k - 1, obj)
        elif len(arr) == len(rows):
            got.setdefault(pos, obj)
    return got


async def label_batch(rows: list[dict]) -> list[dict]:
    """平台拒绝整批请求（多为内容审核）时拆成两半分别重试，最终只把被拒的那一句判为不合规。"""
    try:
        return await _label_batch(rows)
    except LLMUnavailable as e:
        if str(e) != "BadRequestError":                     # 账号欠费、熔断等：不拆批，交给上层停止或下次重试
            raise
        if len(rows) == 1:
            return [{**rows[0], "status": "invalid", "error": "平台拒绝（可能是内容审核）"}]
        mid = len(rows) // 2
        return await label_batch(rows[:mid]) + await label_batch(rows[mid:])


async def _label_batch(rows: list[dict]) -> list[dict]:
    """按编号对应结果；漏掉的条目单独补标一次（只发漏掉的那几条），仍然缺失的才判为不合规。"""
    got = await _request(rows)
    missing = [i for i in range(len(rows)) if i not in got]
    if missing:
        retry = await _request([rows[i] for i in missing])
        for j, i in enumerate(missing):
            if j in retry:
                got[i] = retry[j]
    arr = [got.get(i) for i in range(len(rows))]
    results = []
    for r, raw in zip(rows, arr):
        if raw is None:
            results.append({**r, "status": "invalid", "error": "老师模型两次都漏标了这一条"})
            continue
        try:
            fixed, fixes = normalize(raw)
        except Exception as e:                               # 任何意外格式都只影响这一条，不能让整个进程退出
            results.append({**r, "status": "invalid", "error": f"格式无法处理：{type(e).__name__}", "raw_label": raw})
            continue
        try:
            label = canonical(Understanding.model_validate(fixed))
        except ValidationError as e:
            msg = "; ".join(f"{'.'.join(map(str, x['loc']))}: {x['msg']}" for x in e.errors())[:200]
            results.append({**r, "status": "invalid", "error": msg, "raw_label": raw})
            continue
        diffs, notes = judge(label, r["target"])
        results.append({**r, "label": label, "status": "conflict" if diffs else "accepted",
                        "diffs": diffs, "notes": notes, "fixes": fixes})
    return results


async def run(raw_path: Path, out_path: Path, batch: int = 20, concurrency: int = 4, redo_invalid: bool = False) -> dict:
    if redo_invalid:                                         # 去掉之前不合规的结果，让这些句子重新标注
        kept = [r for r in read_jsonl(out_path) if r.get("status") != "invalid"]
        write_jsonl(out_path, kept)
    rows = read_jsonl(raw_path)
    done = {r["id"] for r in read_jsonl(out_path)}
    todo = [r for r in rows if r["id"] not in done]
    batches = [todo[i:i + batch] for i in range(0, len(todo), batch)]
    progress(f"共 {len(rows)} 句，已标注 {len(done)}，本次 {len(todo)} 句 / {len(batches)} 批")
    sem = asyncio.Semaphore(concurrency)
    stats = {"accepted": 0, "conflict": 0, "invalid": 0, "fixed": 0, "failed_batches": 0, "stopped": None}

    async def one(chunk: list[dict]) -> None:
        if stats["stopped"]:
            return
        async with sem:
            try:
                results = await label_batch(chunk)
            except BudgetExceeded as e:
                stats["stopped"] = str(e)
                return
            except LLMUnavailable as e:
                stats["failed_batches"] += 1
                progress(f"一批标注失败：{e}（下次运行会重试）")
                return
            append_jsonl(out_path, results)
            for r in results:
                stats[r["status"]] += 1
                stats["fixed"] += bool(r.get("fixes"))
            progress(f"已标注 {sum(stats[k] for k in ('accepted', 'conflict', 'invalid'))} 句")

    await asyncio.gather(*(one(c) for c in batches))
    return stats


def main() -> None:
    ap = argparse.ArgumentParser(description="批量标注并与目标规格对比")
    ap.add_argument("--raw", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--batch", type=int, default=20)
    ap.add_argument("--concurrency", type=int, default=4)
    ap.add_argument("--redo-invalid", action="store_true", help="重新标注之前不合规的样本")
    args = ap.parse_args()
    print(json.dumps(asyncio.run(run(Path(args.raw), Path(args.out), args.batch, args.concurrency, args.redo_invalid)),
                     ensure_ascii=False))


if __name__ == "__main__":
    main()
