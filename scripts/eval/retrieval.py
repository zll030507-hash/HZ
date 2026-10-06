"""知识库检索评测：审核用 Excel 导出 / 导回、在评测集上评测检索、扫描盲区阈值。不联网、不花钱。

审核表：审核人只看中文——每题按"可接受的资料"展开成多行，显示资料名称和原文，用下拉选择判断（能 / 部分能 / 不能、
确实没有 / 其实有），补充资料时写中文名称即可；编号等程序用的列隐藏在右侧。

评测集：data/eval/retrieval/v1.jsonl（审核定版后只追加、不修改），每行
    {"id", "query", "intent", "expected": [可接受的条目编号；空表示应判为盲区], "source", "split": "dev" | "test", "notes"}

用法（在 newhackersong/ 目录下）：
    # 导出审核表（草稿 → Excel），审核后导回定版
    backend/.venv/Scripts/python scripts/eval/retrieval.py export --in data/eval/retrieval/draft_v1.jsonl --out data/eval/retrieval/审核_v1.xlsx
    backend/.venv/Scripts/python scripts/eval/retrieval.py import --xlsx data/eval/retrieval/审核_v1.xlsx --out data/eval/retrieval/v1.jsonl
    # 评测（在临时空库中导入澄星知识库，不读本机数据库）
    backend/.venv/Scripts/python scripts/eval/retrieval.py run --in data/eval/retrieval/v1.jsonl

    # 小模型实际意图：先生成推理输入（只含新写问法；测试集原句已有推理结果），在 Notebook 上推理后带回
    backend/.venv/Scripts/python scripts/eval/retrieval.py model-input --in data/eval/retrieval/v1.jsonl --out data/upload/retrieval_input.jsonl
    backend/.venv/Scripts/python scripts/eval/retrieval.py run --in data/eval/retrieval/v1.jsonl \
        --pred data/eval/v1/results/exp04.raw.jsonl --pred data/eval/retrieval/results/exp04_retrieval.raw.jsonl

模式：none（不限类别）、intent（按人工标注的意图限定资料类别 = 理解模型完全正确时的理想情况）、
intent+trigger（同 intent，限定类别查不到时，家长原话整句命中某条资料的触发词就不限类别用它，与线上 brain 一致）；
提供 --pred 时增加 model_i（按小模型的主意图分流）、model_i2（主意图或次意图属于知识类就检索，两者的资料类别合并）、
model_i2+trigger（model_i2 加上整句命中补充，即当前线上规则）。
小模型模式按计划中的接入规则先决定检索不检索：要转人工、带风险标签（个人信息除外）、问题类型不是事实 / 流程 / 建议、
意图不属于知识类的，不检索，按转人工计。缺少推理结果的题不计入小模型模式。
阈值规则：在调参集（dev）上，回答准确率 ≥ 90% 的阈值中选覆盖率最高的；覆盖率相同时取较高（更保守）的阈值。
最终效果只看测试集（test）。结果写到 data/eval/retrieval/results/。
"""
import argparse
import json
import os
import sys
import tempfile
from pathlib import Path

from openpyxl import Workbook, load_workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.worksheet.datavalidation import DataValidation

ROOT = Path(__file__).resolve().parents[2]
RESULTS = ROOT / "data" / "eval" / "retrieval" / "results"
THRESHOLDS = [round(0.10 + 0.05 * k, 2) for k in range(17)]          # 0.10 … 0.90
MIN_PRECISION = 0.90
MODES = ("none", "intent")
MODEL_MODES = ("model_i", "model_i2")
RETRIEVE_Q = {"fact", "process", "advice"}          # 这几类问题类型才检索；寒暄、陈述、投诉不检索，避免误记盲区

# ---------- 审核表：审核人只看中文、做下拉选择；编号等程序用的列隐藏在右侧 ----------
CATEGORY_CN = {"org": "机构", "campus": "校区", "coach": "老师", "course": "课程", "policy": "政策", "faq": "问答"}
SOURCE_CN = {"handwritten": "新写问法"}
ASK_MARK = "【请定夺】"
TRIAL_CODE = "F04"                                                   # 可以先试听吗？
# 每行的类型 → 下拉选项（第一项是不填时的默认含义）
CHOICES = {
    "entry": ["能", "部分能", "不能", "删除此题"],        # 这条资料能回答这个问题吗？
    "gap": ["确实没有", "其实有", "删除此题"],             # 知识库确实没有答案吗？
    "ask": ["算", "不算"],                                  # 【请定夺】的追加问题，必须填
}
REJECT, DROP_Q, HAS_ANSWER, ACCEPT = "不能", "删除此题", "其实有", "算"
# (表头, 键, 宽度, 是否隐藏)
COLUMNS = [("题号", "id", 11, False), ("来源", "source", 10, False), ("家长问法", "query", 34, False),
           ("系统应该用这条资料回答", "entry", 26, False), ("资料内容", "content", 60, False), ("备注", "notes", 26, False),
           ("判断（下拉选择）", "verdict", 12, False),
           ("补充说明：选'其实有'时，或还有别的资料也能回答时，写资料名称（多个用顿号隔开）", "extra", 30, False),
           ("审核意见", "comment", 24, False),
           ("编号", "code", 8, True), ("来源编码", "src", 8, True), ("行类型", "kind", 8, True), ("意图", "intent", 8, True), ("调参/测试", "split", 8, True)]


def read_jsonl(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def write_jsonl(path: Path, rows) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8")


def kb_entries() -> dict[str, dict]:
    """知识库条目编号 → {category, name, content, public}，审核表中显示中文名称和资料原文。"""
    sys.path.insert(0, str(ROOT / "backend"))
    from app.services import kb_import
    kb = json.loads((ROOT / "data" / "demo" / "knowledge-base.json").read_text(encoding="utf-8"))
    out = {}
    for e in kb_import.build_entities(kb):
        parts = [p for p in (e.title, "、".join(e.tags), e.target_ages and f"适合 {e.target_ages}",
                             e.pedagogy_highlight, e.body) if p]
        out[e.code] = {"category": e.category, "name": e.name, "content": "；".join(parts) or "（只有价格数据，家长端检索不到）",
                       "public": e.visibility == "public"}
    return out


def label(entry: dict) -> str:
    return f"【{CATEGORY_CN[entry['category']]}】{entry['name']}" + ("" if entry["public"] else "（家长看不到）")


def _key(text: str) -> str:
    return "".join(ch for ch in text if ch.isalnum()).lower()


def resolve(text: str, entries: dict[str, dict]) -> tuple[list[str], list[str]]:
    """补充说明里的资料名称 → 编号。支持名称（带不带标点、带不带"问答："等类别前缀都行）或编号；返回（编号，无法识别的）。"""
    by_key = {}
    for code, e in entries.items():
        by_key[_key(code)] = code
        by_key[_key(e["name"])] = code
        by_key[_key(CATEGORY_CN[e["category"]] + e["name"])] = code
    codes, unknown = [], []
    for raw in (p.strip() for p in text.replace("，", "、").replace(",", "、").replace("；", "、").split("、")):
        if not raw:
            continue
        k = _key(raw.strip("【】[]"))
        code = by_key.get(k)
        if code is None:                       # 没有完全匹配时，接受唯一的包含匹配（如"退费"→ 退费规则）
            hits = {c for kk, c in by_key.items() if k and (k in kk or kk in k) and len(kk) > 1}
            code = hits.pop() if len(hits) == 1 else None
        (codes if code else unknown).append(code or raw)
    return codes, unknown


def export(rows: list[dict], out: Path, entries: dict[str, dict]) -> None:
    wb = Workbook()
    ws = wb.active
    ws.title = "审核表"
    for col, (title, _, width, hidden) in enumerate(COLUMNS, 1):
        cell = ws.cell(row=1, column=col, value=title)
        cell.font = Font(bold=True)
        cell.fill = PatternFill("solid", fgColor="FFE8D6")
        cell.alignment = Alignment(wrap_text=True, vertical="top")
        ws.column_dimensions[cell.column_letter].width = width
        ws.column_dimensions[cell.column_letter].hidden = hidden
    validations = {kind: DataValidation(type="list", formula1='"' + ",".join(opts) + '"', allow_blank=True)
                   for kind, opts in CHOICES.items()}
    for dv in validations.values():
        ws.add_data_validation(dv)
    verdict_col = [key for _, key, _, _ in COLUMNS].index("verdict") + 1
    shades = (PatternFill("solid", fgColor="FFFFFF"), PatternFill("solid", fgColor="F3F6FA"))

    for q, r in enumerate(rows):
        base = {"id": r["id"], "source": SOURCE_CN.get(r["source"], "测试集原句"), "src": r["source"], "query": r["query"],
                "notes": r["notes"].replace(ASK_MARK, "").strip("；"), "intent": r["intent"], "split": r["split"]}
        lines = [{**base, "entry": label(entries[c]), "content": entries[c]["content"], "code": c, "kind": "entry"}
                 for c in r["expected"]]
        if not r["expected"]:
            lines.append({**base, "entry": "【无】知识库没有答案，应转人工", "content": "—", "code": "", "kind": "gap"})
        if ASK_MARK in r["notes"]:
            lines.append({**base, "entry": f"追加问题：这句话末尾还问了试听，系统如果回答{label(entries[TRIAL_CODE])}，也算答对吗？",
                          "content": entries[TRIAL_CODE]["content"], "code": TRIAL_CODE, "kind": "ask"})
        for k, line in enumerate(lines):
            if k:                                # 同一题的后续行只留题号，问法不重复显示
                line = {**line, "source": "", "query": "↑ 同上", "notes": ""}
            ws.append([line.get(key, "") for _, key, _, _ in COLUMNS])
            validations[line["kind"]].add(ws.cell(row=ws.max_row, column=verdict_col))
            for cell in ws[ws.max_row]:
                cell.alignment = Alignment(wrap_text=True, vertical="top")
                cell.fill = shades[q % 2]
    ws.freeze_panes = "D2"

    ref = wb.create_sheet("知识库条目一览")
    ref.append(["类别", "名称", "资料内容", "家长端能否检索到"])
    order = list(CATEGORY_CN)
    for code, e in sorted(entries.items(), key=lambda kv: (order.index(kv[1]["category"]), kv[0])):
        ref.append([CATEGORY_CN[e["category"]], e["name"], e["content"], "能" if e["public"] else "不能（仅内部）"])
    for col, width in zip("ABCD", (8, 26, 90, 14)):
        ref.column_dimensions[col].width = width
    for row in ref.iter_rows():
        for cell in row:
            cell.alignment = Alignment(wrap_text=True, vertical="top")
    ref.freeze_panes = "A2"

    guide = wb.create_sheet("审核说明")
    for line in (
        "目的：检查'家长这样问时，系统该用哪条资料回答'是否标得对。系统回答时，排第一的资料是表中标为'能 / 部分能'的任意一条，就算答对。",
        "每道题占一行或多行（底色相同的是同一题）：",
        "  · 有对应资料的行：判断这条资料能不能回答这个问题，选'能 / 部分能 / 不能'。一句话问了两件事，只答了其中一件，选'部分能'（算答对）。",
        "  · 写着'【无】知识库没有答案'的行：如果知识库确实没有，选'确实没有'；如果其实有，选'其实有'，并在补充说明里写资料名称（可在'知识库条目一览'里找）。",
        "  · 追加问题行（句末还问了试听）：选'算'或'不算'，必须填。",
        "  · 觉得还有别的资料也能回答：在补充说明里写上资料名称即可。",
        "  · 整道题不合适（如说法太奇怪）：在任意一行选'删除此题'。",
        "不填等于同意：有资料的行视为'能'，'【无】'行视为'确实没有'。",
        "家长端检索不到'（家长看不到）'的资料（上课时间如何安排、价格与优惠），所以这类问题应判为没有答案。",
        "定版后评测集只追加新题，不修改已有题目。",
    ):
        guide.append([line])
    guide.column_dimensions["A"].width = 130
    out.parent.mkdir(parents=True, exist_ok=True)
    wb.save(out)


def import_xlsx(path: Path, entries: dict[str, dict]) -> tuple[list[dict], list[str]]:
    """导回审核表：按题汇总各行的判断，得到每题可接受的资料编号（空 = 应判为盲区）。有错列出行号。"""
    ws = load_workbook(path, read_only=True)["审核表"]
    keys = [key for _, key, _, _ in COLUMNS]
    questions: dict[str, dict] = {}
    errors = []
    for n, values in enumerate(ws.iter_rows(min_row=2, values_only=True), 2):
        v = {k: ("" if x is None else str(x).strip()) for k, x in zip(keys, values)}
        if not v["id"]:
            continue
        q = questions.setdefault(v["id"], {"row": {"id": v["id"], "query": v["query"], "intent": v["intent"],
                                                   "split": v["split"], "notes": v["notes"], "source": v["src"]},
                                           "codes": [], "drop": False, "comments": []})
        if v["verdict"] and v["verdict"] not in CHOICES[v["kind"]]:
            errors.append(f"第 {n} 行：判断只能是 {' / '.join(CHOICES[v['kind']])}")
            continue
        if v["comment"]:
            q["comments"].append(v["comment"])
        if v["verdict"] == DROP_Q:
            q["drop"] = True
        elif v["kind"] == "entry" and v["verdict"] != REJECT:
            q["codes"].append(v["code"])
        elif v["kind"] == "ask":
            if not v["verdict"]:
                errors.append(f"第 {n} 行（{v['id']}）：追加问题必须选'算'或'不算'")
            elif v["verdict"] == ACCEPT:
                q["codes"].append(v["code"])
        if v["extra"]:
            codes, unknown = resolve(v["extra"], entries)
            if unknown:
                errors.append(f"第 {n} 行（{v['id']}）：补充说明中无法识别的资料名称 {unknown}，请对照'知识库条目一览'填写")
            q["codes"].extend(codes)
        elif v["kind"] == "gap" and v["verdict"] == HAS_ANSWER:
            errors.append(f"第 {n} 行（{v['id']}）：选了'其实有'，请在补充说明里写资料名称")

    rows = []
    for q in questions.values():
        if q["drop"]:
            continue
        row = {**q["row"], "expected": list(dict.fromkeys(q["codes"]))}
        if q["comments"]:
            row["review"] = "；".join(q["comments"])
        rows.append(row)
    return rows, errors


# ---------- 评测 ----------
def outcome(expected: list[str], top: str | None, score: float, threshold: float) -> str:
    """一题在某个阈值下的结果：correct 答对 / wrong 答错（含盲区题被硬答）/ escalated 转人工。"""
    if score < threshold or top is None:
        return "escalated"
    return "correct" if top in expected else "wrong"


def sweep(rows: list[dict], thresholds=THRESHOLDS) -> list[dict]:
    """rows 中每题需有 expected、top（第一名条目编号）、score（最高分）。"""
    answerable = sum(1 for r in rows if r["expected"])
    gaps = len(rows) - answerable
    table = []
    for t in thresholds:
        res = [outcome(r["expected"], r["top"], r["score"], t) for r in rows]
        answered = sum(x != "escalated" for x in res)
        correct = res.count("correct")
        gap_ok = sum(1 for r, x in zip(rows, res) if not r["expected"] and x == "escalated")
        table.append({
            "threshold": t,
            "precision": round(correct / answered, 4) if answered else 1.0,     # 回答准确率
            "coverage": round(correct / answerable, 4) if answerable else 0.0,  # 能答的题里答对的比例
            "gap_detection": round(gap_ok / gaps, 4) if gaps else 1.0,          # 答不了的题里正确转人工的比例
            "answered": answered, "correct": correct, "wrong": res.count("wrong"),
        })
    return table


def choose(table: list[dict], min_precision: float = MIN_PRECISION) -> dict | None:
    ok = [row for row in table if row["precision"] >= min_precision and row["answered"]]
    if not ok:
        return None
    return max(ok, key=lambda row: (row["coverage"], row["threshold"]))


def ranking(rows: list[dict]) -> dict:
    answerable = [r for r in rows if r["expected"]]
    n = len(answerable) or 1
    return {"hit@1": round(sum(r["top"] in r["expected"] for r in answerable) / n, 4),
            "hit@3": round(sum(bool(set(r["top3"]) & set(r["expected"])) for r in answerable) / n, 4)}


def load_predictions(paths: list[Path]) -> dict[str, dict | None]:
    """读取 Notebook 推理结果（每行 id + 原始输出）。输出无法解析为 JSON 的记为 None（线上会退回兜底，这里按不检索计）。"""
    preds: dict[str, dict | None] = {}
    for path in paths:
        for r in read_jsonl(path):
            try:
                preds[r["id"]] = json.loads(r["output"])
            except (json.JSONDecodeError, TypeError):
                preds[r["id"]] = None
    return preds


def prediction_of(row: dict, preds: dict) -> tuple[bool, dict | None]:
    """评测集的一题 → 对应的推理结果。测试集原句按测试集编号查，新写问法按评测集编号查。返回（是否有结果，结果）。"""
    key = row["source"].split(":", 1)[1] if row["source"].startswith("test_v1:") else row["id"]
    return key in preds, preds.get(key)


def categories_from(pred: dict | None, mapping: dict, use_i2: bool) -> tuple[str, ...] | None:
    """按接入规则决定检索不检索、在哪些类别里检索。返回 None 表示不检索。"""
    if not pred or pred.get("h") or [r for r in pred.get("r", []) if r != "pii"] or pred.get("q") not in RETRIEVE_Q:
        return None
    intents = [pred.get("i")] + ([pred.get("i2")] if use_i2 and pred.get("i2") else [])
    cats = tuple(dict.fromkeys(c for i in intents for c in mapping.get(i, ())))
    return cats or None


def retrieve(rows: list[dict], preds: dict | None = None) -> dict[str, list[dict]]:
    """在临时空库中导入澄星知识库，逐题检索（家长端视角、不记盲区）。返回 {模式: 带 top / top3 / score 的行}。"""
    with tempfile.TemporaryDirectory() as tmp:
        os.environ["EDU_DB_PATH"] = str(Path(tmp) / "eval.db")
        sys.path.insert(0, str(ROOT / "backend"))
        from app.services import storage_service as st
        st.init_db()
        code_of = {e.entity_id: e.code for e in st.list_entities(limit=100)[0]}
        mapping = st.CATEGORIES_BY_INTENT

        def run(r: dict, cats, retrieved: bool = True, trigger: bool = False) -> dict:
            if not retrieved:
                return {**r, "top": None, "top3": [], "score": 0.0, "retrieved": False}
            res = st.search(r["query"], audience="parent", k=3, record_miss=False, categories=cats)
            codes = [code_of[h.entity_id] for h in res.hits]
            out = {**r, "top": codes[0] if codes else None, "top3": codes, "score": res.best_score, "retrieved": True}
            if trigger and cats and res.best_score < st.MISS_THRESHOLD:   # 线上规则：限定类别查不到时，整句命中触发词就用它
                hit = st.trigger_match(r["query"], "parent")
                if hit:
                    out.update(top=code_of[hit.entity_id], top3=[code_of[hit.entity_id]], score=1.0, trigger=True)
            return out

        out = {"none": [run(r, None) for r in rows],
               "intent": [run(r, mapping.get(r["intent"])) for r in rows],
               "intent+trigger": [run(r, mapping.get(r["intent"]), trigger=True) for r in rows]}
        if preds is not None:
            for mode in MODEL_MODES:
                scored = []
                for r in rows:
                    has, pred = prediction_of(r, preds)
                    if not has:
                        continue
                    cats = categories_from(pred, mapping, use_i2=mode == "model_i2")
                    scored.append({**run(r, cats, retrieved=cats is not None), "pred": pred})
                out[mode] = scored
            out["model_i2+trigger"] = [{**run(r, cats, retrieved=cats is not None, trigger=True), "pred": pred}
                                       for r in rows for has, pred in [prediction_of(r, preds)] if has
                                       for cats in [categories_from(pred, mapping, use_i2=True)]]
    return out


def evaluate(scored: dict[str, list[dict]]) -> dict:
    summary = {}
    for mode, rows in scored.items():
        dev = [r for r in rows if r["split"] == "dev"]
        test = [r for r in rows if r["split"] == "test"]
        dev_table = sweep(dev)
        chosen = choose(dev_table)
        test_at = next(row for row in sweep(test) if row["threshold"] == chosen["threshold"]) if chosen else None
        answerable = [r for r in rows if r["expected"]]
        summary[mode] = {"n": len(rows), "not_retrieved": {
                             "answerable": sum(1 for r in answerable if not r.get("retrieved", True)),
                             "gap": sum(1 for r in rows if not r["expected"] and not r.get("retrieved", True))},
                         "dev": {"ranking": ranking(dev), "sweep": dev_table, "chosen": chosen},
                         "test": {"ranking": ranking(test), "at_chosen": test_at}}
    return summary


def model_input(rows: list[dict]) -> list[dict]:
    """新写问法 → Notebook 推理输入（与训练时的格式一致：TRAIN_SYSTEM + 顾问上一句 / 家长这一句）。
    新写问法没有上下文，顾问上一句用剧本欢迎语（标注规范：会话开始时为欢迎语）。测试集原句已有推理结果，不重复推理。"""
    sys.path.insert(0, str(ROOT / "scripts" / "dataset"))
    from split import TRAIN_SYSTEM
    welcome = json.loads((ROOT / "data" / "demo" / "chat-script.json").read_text(encoding="utf-8"))["nodes"]["welcome"]["reply"]
    return [{"id": r["id"], "messages": [
        {"role": "system", "content": TRAIN_SYSTEM},
        {"role": "user", "content": f"顾问上一句：{welcome}\n家长这一句：{r['query']}"}]}
        for r in rows if not r["source"].startswith("test_v1:")]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("export")
    p.add_argument("--in", dest="inp", type=Path, required=True)
    p.add_argument("--out", type=Path, required=True)
    p = sub.add_parser("import")
    p.add_argument("--xlsx", type=Path, required=True)
    p.add_argument("--out", type=Path, required=True)
    p = sub.add_parser("model-input")
    p.add_argument("--in", dest="inp", type=Path, required=True)
    p.add_argument("--out", type=Path, required=True)
    p = sub.add_parser("run")
    p.add_argument("--in", dest="inp", type=Path, required=True)
    p.add_argument("--pred", type=Path, action="append", default=[], help="Notebook 推理结果（可多个）")
    args = parser.parse_args()

    if args.cmd == "export":
        rows = read_jsonl(args.inp)
        export(rows, args.out, kb_entries())
        print(json.dumps({"ok": True, "rows": len(rows), "out": str(args.out)}, ensure_ascii=False))
    elif args.cmd == "import":
        if args.out.exists():
            sys.exit(json.dumps({"ok": False, "error": f"{args.out} 已存在：评测集定版后只追加、不覆盖"}, ensure_ascii=False))
        rows, errors = import_xlsx(args.xlsx, kb_entries())
        if errors:
            sys.exit(json.dumps({"ok": False, "errors": errors}, ensure_ascii=False, indent=1))
        write_jsonl(args.out, rows)
        print(json.dumps({"ok": True, "rows": len(rows), "out": str(args.out)}, ensure_ascii=False))
    elif args.cmd == "model-input":
        rows = model_input(read_jsonl(args.inp))
        write_jsonl(args.out, rows)
        print(json.dumps({"ok": True, "rows": len(rows), "out": str(args.out)}, ensure_ascii=False))
    else:
        scored = retrieve(read_jsonl(args.inp), load_predictions(args.pred) if args.pred else None)
        summary = evaluate(scored)
        tag = args.inp.stem
        RESULTS.mkdir(parents=True, exist_ok=True)
        for mode, rows in scored.items():
            write_jsonl(RESULTS / f"{tag}.{mode}.predictions.jsonl", rows)
        (RESULTS / f"{tag}.summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=1), encoding="utf-8")
        brief = {mode: {"n": s["n"], "not_retrieved": s["not_retrieved"],
                        "dev_chosen": s["dev"]["chosen"], "test_at_chosen": s["test"]["at_chosen"],
                        "test_ranking": s["test"]["ranking"]} for mode, s in summary.items()}
        print(json.dumps(brief, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
