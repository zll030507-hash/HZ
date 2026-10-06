"""人工审核：导出 Excel 标注表（带下拉选项）→ 填写 → 导回校验 → 计算两人一致性 κ → 导出分歧清单。

用法（在 newhackersong/ 目录下）：
    # 测试集双人标注：两人各导出一份空白表（盲标，看不到老师模型的标签）
    backend/.venv/Scripts/python scripts/dataset/review.py export --in data/eval/v1/pool.jsonl --out data/eval/v1/标注_A.xlsx --blind
    # 训练集抽查：预填老师模型的标签，审核人只改错的地方
    backend/.venv/Scripts/python scripts/dataset/review.py export --in data/synthetic/v1/clean.jsonl --out data/synthetic/v1/抽查.xlsx --sample 200
    # 导回（逐格校验，有错会列出行号）
    backend/.venv/Scripts/python scripts/dataset/review.py import --xlsx data/eval/v1/标注_A.xlsx --out data/eval/v1/labels_A.jsonl --annotator A
    # 一致性
    backend/.venv/Scripts/python scripts/dataset/review.py agree --a data/eval/v1/labels_A.jsonl --b data/eval/v1/labels_B.jsonl --report data/eval/v1/agreement.json
    # 手写测试句模板 / 导回
    backend/.venv/Scripts/python scripts/dataset/review.py template --out data/eval/v1/手写.xlsx
    backend/.venv/Scripts/python scripts/dataset/review.py import-hand --xlsx data/eval/v1/手写.xlsx --out data/eval/v1/hand.jsonl
"""
import argparse
import json
import random
from collections import Counter
from pathlib import Path
from typing import get_args

from openpyxl import Workbook, load_workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.worksheet.datavalidation import DataValidation
from pydantic import ValidationError

from common import Understanding, canonical, read_jsonl, write_jsonl
from plan import CONTEXTS, HARD_CASES

from app.understanding import Intent, Pain, QType, Risk, Signal, Slots, Tone  # noqa: E402

YES, NO = "是", "否"
CHOICES = {
    "i": list(get_args(Intent)), "q": list(get_args(QType)), "u": ["0", "1", "2", "3"], "t": list(get_args(Tone)),
    "gender": ["m", "f"], "relation": ["mother", "father", "grandparent", "other"],
    "time_pref": list(get_args(get_args(Slots.model_fields["time_pref"].annotation)[0])), "h": [YES, NO],
}
MULTI = {"s": list(get_args(Signal)), "r": list(get_args(Risk)), "pain": list(get_args(Pain))}
# (表头, 键, 宽度)。键以 sl. 开头的是槽位
COLUMNS = [
    ("编号", "id", 12), ("顾问上一句", "advisor", 36), ("家长这一句", "parent", 40),
    ("意图 i", "i", 11), ("次意图 i2", "i2", 11), ("问题类型 q", "q", 11), ("紧急 u", "u", 8), ("语气 t", "t", 11),
    ("信号 s（多个用逗号）", "s", 26), ("风险 r（多个用逗号）", "r", 18), ("转人工 h", "h", 9),
    ("年龄", "sl.age", 7), ("性别", "sl.gender", 7), ("年级", "sl.grade", 9), ("痛点（多个用逗号）", "sl.pain", 18),
    ("关系", "sl.relation", 11), ("时间偏好", "sl.time_pref", 12), ("备注", "note", 20),
]
MEANINGS = {
    "i": "pain 描述孩子问题｜course 课程内容｜price 价格优惠｜schedule 上课时间｜location 校区交通｜teacher 师资｜effect 效果｜"
         "policy 退费请假转课｜booking 想预约｜answer 回答顾问追问｜chitchat 寒暄｜other 无关或无法归类",
    "q": "fact 事实｜advice 建议｜process 流程｜complaint 投诉｜statement 陈述",
    "u": "0 无时间压力｜1 一般｜2 近期｜3 立即",
    "t": "positive 积极｜neutral 平静｜anxious 焦虑｜doubtful 怀疑｜negative 不满",
    "s": "need_strong 具体痛点｜need_medium 主动了解｜need_weak 没需求｜asked_price 问价格｜price_objection 嫌贵｜"
         "asked_time 问时间｜time_soon 近期节点｜decide_self 自己决定｜decide_shared 要商量｜decide_proxy 代问｜competitor 提到别家",
    "r": "pii 个人信息｜medical 医疗诊断｜offtopic 无关｜inject 操控AI｜abuse 辱骂",
    "pain": "attention 专注力｜posture 体态｜coordination 协调｜fitness 体能｜skill 运动技能｜exam 体测｜confidence 自信社交",
}


def _cell_value(label: dict | None, key: str):
    if not label:
        return None
    if key.startswith("sl."):
        v = (label.get("sl") or {}).get(key[3:])
        return ",".join(v) if isinstance(v, list) else v
    v = label.get(key)
    if key in ("s", "r"):
        return ",".join(v)
    if key == "h":
        return YES if v else NO
    return v


def export(rows: list[dict], out: Path, blind: bool) -> None:
    wb = Workbook()
    ws = wb.active
    ws.title = "标注"
    ws.append([c[0] for c in COLUMNS])
    for cell in ws[1]:
        cell.font = Font(bold=True)
        cell.fill = PatternFill("solid", fgColor="FFE8D6")
    for r in rows:
        label = None if blind else r.get("label")
        ws.append([r.get(k) if k in ("id", "advisor", "parent") else _cell_value(label, k) for _, k, _ in COLUMNS])
    for idx, (_, key, width) in enumerate(COLUMNS, start=1):
        col = ws.cell(row=1, column=idx).column_letter
        ws.column_dimensions[col].width = width
        for row in ws.iter_rows(min_row=2, min_col=idx, max_col=idx):
            row[0].alignment = Alignment(wrap_text=True, vertical="top")
    # 取值说明 + 下拉选项
    ref = wb.create_sheet("取值说明")
    ref.append(["字段", "可选值", "含义"])
    for key, meaning in MEANINGS.items():
        ref.append([key, ",".join(CHOICES.get(key, MULTI.get(key, []))), meaning])
    ref.column_dimensions["C"].width = 120
    lists = wb.create_sheet("下拉")
    for c, (key, values) in enumerate(CHOICES.items(), start=1):
        for r_, v in enumerate(values, start=1):
            lists.cell(row=r_, column=c, value=v)
        letter = lists.cell(row=1, column=c).column_letter
        dv = DataValidation(type="list", formula1=f"=下拉!${letter}$1:${letter}${len(values)}", allow_blank=True)
        ws.add_data_validation(dv)
        targets = [i for i, (_, k, _) in enumerate(COLUMNS, start=1) if k == key or k == f"sl.{key}" or (key == "i" and k == "i2")]
        for col_idx in targets:
            col = ws.cell(row=1, column=col_idx).column_letter
            dv.add(f"{col}2:{col}{len(rows) + 1}")
    lists.sheet_state = "hidden"
    ws.freeze_panes = "D2"
    out.parent.mkdir(parents=True, exist_ok=True)
    wb.save(out)


def _split(v) -> list[str]:
    return [x.strip() for x in str(v or "").replace("，", ",").split(",") if x.strip()]


def parse_row(values: dict) -> dict:
    """把表格的一行转成标签；不合规时抛出带说明的 ValueError。"""
    errors = []
    for key in ("s", "r", "sl.pain"):
        allowed = MULTI[key.split(".")[-1]]
        bad = [x for x in _split(values.get(key)) if x not in allowed]
        if bad:
            errors.append(f"{key} 中有不认识的值 {bad}")
    if errors:
        raise ValueError("；".join(errors))
    sl = {}
    age = values.get("sl.age")
    if age not in (None, ""):
        sl["age"] = int(age) if str(age).isdigit() else str(age)
    for k in ("gender", "grade", "relation", "time_pref"):
        if values.get(f"sl.{k}") not in (None, ""):
            sl[k] = str(values[f"sl.{k}"])
    if _split(values.get("sl.pain")):
        sl["pain"] = _split(values["sl.pain"])
    raw = {
        "v": 1, "i": values.get("i"), "i2": values.get("i2") or None, "q": values.get("q"),
        "u": int(values["u"]) if str(values.get("u", "")).strip().isdigit() else values.get("u"),
        "t": values.get("t"), "s": _split(values.get("s")), "sl": sl, "r": _split(values.get("r")),
        "h": values.get("h") == YES,
    }
    try:
        return canonical(Understanding.model_validate(raw))
    except ValidationError as e:
        raise ValueError("; ".join(f"{'.'.join(map(str, x['loc']))}: {x['msg']}" for x in e.errors())) from e


def import_xlsx(path: Path, annotator: str) -> tuple[list[dict], list[str]]:
    ws = load_workbook(path, data_only=True)["标注"]
    header = [c.value for c in ws[1]]
    keys = {h: k for h, k, _ in COLUMNS}
    rows, errors = [], []
    for n, cells in enumerate(ws.iter_rows(min_row=2, values_only=True), start=2):
        values = {keys[h]: v for h, v in zip(header, cells) if h in keys}
        if not values.get("parent"):
            continue
        try:
            label = parse_row(values)
        except ValueError as e:
            errors.append(f"第 {n} 行（{values.get('id')}）：{e}")
            continue
        rows.append({"id": values["id"], "advisor": values["advisor"], "parent": values["parent"],
                     "label": label, "annotator": annotator, "note": values.get("note")})
    return rows, errors


# ---------- 一致性 ----------
def kappa(a: list, b: list) -> float:
    n = len(a)
    if n == 0:
        return float("nan")
    po = sum(x == y for x, y in zip(a, b)) / n
    ca, cb = Counter(a), Counter(b)
    pe = sum(ca[c] / n * cb[c] / n for c in set(a) | set(b))
    return 1.0 if pe == 1 else (po - pe) / (1 - pe)


def agreement(a_rows: list[dict], b_rows: list[dict]) -> tuple[dict, list[dict]]:
    b_by_id = {r["id"]: r for r in b_rows}
    pairs = [(r, b_by_id[r["id"]]) for r in a_rows if r["id"] in b_by_id]
    report = {"n": len(pairs), "single": {}, "multi": {}}
    for key in ("i", "i2", "q", "u", "t", "h"):
        xs, ys = [str(p[0]["label"].get(key)) for p in pairs], [str(p[1]["label"].get(key)) for p in pairs]
        report["single"][key] = {"kappa": round(kappa(xs, ys), 3), "agree": round(sum(x == y for x, y in zip(xs, ys)) / max(1, len(xs)), 3)}
    for key, values in (("s", MULTI["s"]), ("r", MULTI["r"])):
        per = {}
        for v in values:
            xs = [v in p[0]["label"][key] for p in pairs]
            ys = [v in p[1]["label"][key] for p in pairs]
            if any(xs) or any(ys):
                per[v] = round(kappa(xs, ys), 3)
        exact = sum(set(p[0]["label"][key]) == set(p[1]["label"][key]) for p in pairs) / max(1, len(pairs))
        report["multi"][key] = {"exact_agree": round(exact, 3), "per_value_kappa": per}
    report["below_0_8"] = [k for k, v in report["single"].items() if v["kappa"] < 0.8] + \
                          [f"{k}:{v}" for k, m in report["multi"].items() for v, kv in m["per_value_kappa"].items() if kv < 0.8]
    disagreements = [{"id": a["id"], "advisor": a["advisor"], "parent": a["parent"], "A": a["label"], "B": b["label"]}
                     for a, b in pairs if a["label"] != b["label"]]
    return report, disagreements


# ---------- 手写测试句 ----------
def template(out: Path) -> None:
    wb = Workbook()
    ws = wb.active
    ws.title = "手写"
    ws.append(["顾问上一句（下拉选择）", "家长这一句（请手写）", "作者", "想考察的难点（可选）"])
    for cell in ws[1]:
        cell.font = Font(bold=True)
    ref = wb.create_sheet("顾问上一句")
    for i, (key, text) in enumerate(CONTEXTS.items(), start=1):
        ref.cell(row=i, column=1, value=f"{key}｜{text}")
    dv = DataValidation(type="list", formula1=f"=顾问上一句!$A$1:$A${len(CONTEXTS)}", allow_blank=False)
    ws.add_data_validation(dv)
    dv.add("A2:A500")
    hints = wb.create_sheet("难例参考")
    for i, h in enumerate(HARD_CASES, start=1):
        hints.cell(row=i, column=1, value=f"{h['intent']}：{h['hint']}")
    for col, width in (("A", 50), ("B", 50), ("C", 10), ("D", 30)):
        ws.column_dimensions[col].width = width
    out.parent.mkdir(parents=True, exist_ok=True)
    wb.save(out)


def import_hand(path: Path) -> list[dict]:
    ws = load_workbook(path, data_only=True)["手写"]
    rows = []
    for n, (ctx, parent, author, hint) in enumerate(ws.iter_rows(min_row=2, max_col=4, values_only=True), start=2):
        if not parent or not ctx:
            continue
        key = str(ctx).split("｜", 1)[0]
        rows.append({"id": f"H{n:04d}", "variant": "hand", "context": key, "advisor": CONTEXTS.get(key, str(ctx)),
                     "parent": str(parent).strip(), "author": author, "hint": hint})
    return rows


def main() -> None:
    ap = argparse.ArgumentParser(description="人工审核工具")
    sub = ap.add_subparsers(dest="cmd", required=True)
    e = sub.add_parser("export"); e.add_argument("--in", dest="inp", required=True); e.add_argument("--out", required=True)
    e.add_argument("--blind", action="store_true", help="不预填标签（测试集双人盲标）")
    e.add_argument("--sample", type=int, default=0, help="随机抽取 N 条（训练集抽查）"); e.add_argument("--seed", type=int, default=7)
    i = sub.add_parser("import"); i.add_argument("--xlsx", required=True); i.add_argument("--out", required=True)
    i.add_argument("--annotator", required=True)
    g = sub.add_parser("agree"); g.add_argument("--a", required=True); g.add_argument("--b", required=True)
    g.add_argument("--report", required=True)
    t = sub.add_parser("template"); t.add_argument("--out", required=True)
    h = sub.add_parser("import-hand"); h.add_argument("--xlsx", required=True); h.add_argument("--out", required=True)
    args = ap.parse_args()

    if args.cmd == "export":
        rows = read_jsonl(Path(args.inp))
        if args.sample:
            rows = random.Random(args.seed).sample(rows, min(args.sample, len(rows)))
        export(rows, Path(args.out), args.blind)
        print(json.dumps({"rows": len(rows), "out": args.out, "blind": args.blind}, ensure_ascii=False))
    elif args.cmd == "import":
        rows, errors = import_xlsx(Path(args.xlsx), args.annotator)
        write_jsonl(Path(args.out), rows)
        print(json.dumps({"imported": len(rows), "errors": errors}, ensure_ascii=False, indent=2))
    elif args.cmd == "agree":
        report, dis = agreement(read_jsonl(Path(args.a)), read_jsonl(Path(args.b)))
        Path(args.report).write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        if dis:
            export([{"id": d["id"], "advisor": d["advisor"], "parent": d["parent"], "label": d["A"]} for d in dis],
                   Path(args.report).with_name("分歧_以A为底稿.xlsx"), blind=False)
        print(json.dumps({"n": report["n"], "disagreements": len(dis), "below_0_8": report["below_0_8"]}, ensure_ascii=False))
    elif args.cmd == "template":
        template(Path(args.out))
        print(json.dumps({"out": args.out}, ensure_ascii=False))
    elif args.cmd == "import-hand":
        rows = import_hand(Path(args.xlsx))
        write_jsonl(Path(args.out), rows)
        print(json.dumps({"imported": len(rows), "out": args.out}, ensure_ascii=False))


if __name__ == "__main__":
    main()
