"""检索评测脚本测试（不联网）：结果判定、阈值扫描与选择、审核表导出 / 导回。
运行（在 newhackersong/ 目录下）：backend/.venv/Scripts/python -m pytest scripts/eval/tests -q"""
import sys
from pathlib import Path

import pytest
from openpyxl import load_workbook

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import retrieval  # noqa: E402

ENTRIES = {
    "F04": {"category": "faq", "name": "可以先试听吗？", "content": "可以。首次到店的新学员可购买 9.9 元体验课", "public": True},
    "P-REF": {"category": "policy", "name": "退费规则", "content": "未开课且未领取实体教具的课包，可申请全额退款。", "public": True},
    "F20": {"category": "faq", "name": "可以退款吗？", "content": "未开课且未领取实体教具的可申请全额退款", "public": True},
    "F10": {"category": "faq", "name": "上课时间如何安排？", "content": "必须查询实时排课接口", "public": False},
}


def row(expected, top, score, split="dev"):
    return {"expected": expected, "top": top, "top3": [top] if top else [], "score": score, "split": split}


def test_outcome():
    assert retrieval.outcome(["F04"], "F04", 0.8, 0.5) == "correct"
    assert retrieval.outcome(["F04"], "F20", 0.8, 0.5) == "wrong"
    assert retrieval.outcome([], "F20", 0.8, 0.5) == "wrong"            # 答不了的题被硬答，也算答错
    assert retrieval.outcome(["F04"], "F04", 0.4, 0.5) == "escalated"
    assert retrieval.outcome([], None, 0.0, 0.5) == "escalated"


def test_sweep_and_choose():
    rows = [row(["A"], "A", 0.9), row(["A"], "A", 0.6), row(["A"], "B", 0.55), row([], "C", 0.4)]
    table = {t["threshold"]: t for t in retrieval.sweep(rows, [0.3, 0.5, 0.7])}
    assert table[0.3] == {"threshold": 0.3, "precision": 0.5, "coverage": 0.6667, "gap_detection": 0.0,
                          "answered": 4, "correct": 2, "wrong": 2}
    assert table[0.5]["precision"] == 0.6667 and table[0.5]["gap_detection"] == 1.0
    assert table[0.7]["precision"] == 1.0 and table[0.7]["coverage"] == 0.3333
    assert retrieval.choose(list(table.values()))["threshold"] == 0.7      # 只有 0.7 满足准确率 ≥ 90%
    assert retrieval.choose([{"threshold": 0.9, "precision": 1.0, "coverage": 0, "answered": 0}]) is None


def test_choose_prefers_higher_threshold_on_tie():
    table = [{"threshold": 0.6, "precision": 0.95, "coverage": 0.5, "answered": 5},
             {"threshold": 0.7, "precision": 1.0, "coverage": 0.5, "answered": 5}]
    assert retrieval.choose(table)["threshold"] == 0.7


def test_ranking():
    rows = [row(["A"], "A", 0.9), {**row(["A"], "B", 0.9), "top3": ["B", "A"]}, row([], "C", 0.1)]
    assert retrieval.ranking(rows) == {"hit@1": 0.5, "hit@3": 1.0}     # 盲区题不计入排序指标


def _fill(xlsx, edits):
    """edits: [(第几行, {表头键: 值})]，行号从 2 开始。"""
    wb = load_workbook(xlsx)
    ws = wb["审核表"]
    col = {key: k + 1 for k, (_, key, _, _) in enumerate(retrieval.COLUMNS)}
    for row, values in edits:
        for key, value in values.items():
            ws.cell(row=row, column=col[key], value=value)
    wb.save(xlsx)


def _rows():
    return [
        {"id": "RH-001", "query": "能先体验吗", "intent": "booking", "expected": ["F04"], "source": "handwritten", "split": "dev", "notes": ""},
        {"id": "RH-002", "query": "能退钱吗", "intent": "policy", "expected": ["F20", "P-REF"], "source": "handwritten", "split": "test", "notes": ""},
        {"id": "RT-X1", "query": "管午饭吗", "intent": "course", "expected": [], "source": "test_v1:X1", "split": "dev", "notes": ""},
        {"id": "RT-X2", "query": "练啥？能试听吗", "intent": "course", "expected": ["P-REF"], "source": "test_v1:X2", "split": "dev",
         "notes": "示例【请定夺】句末还问了试听"},
        {"id": "RH-005", "query": "删掉这题", "intent": "course", "expected": [], "source": "handwritten", "split": "dev", "notes": ""},
    ]


def test_export_shows_chinese_and_hides_codes(tmp_path):
    xlsx = tmp_path / "审核.xlsx"
    retrieval.export(_rows(), xlsx, ENTRIES)
    wb = load_workbook(xlsx)
    ws = wb["审核表"]
    head = [c.value for c in ws[1]]
    assert ws.column_dimensions[ws.cell(row=1, column=head.index("编号") + 1).column_letter].hidden
    visible = " ".join(str(c.value) for row in ws.iter_rows(min_row=2) for c in row
                       if not ws.column_dimensions[c.column_letter].hidden and c.value)
    assert "【问答】可以先试听吗？" in visible and "【政策】退费规则" in visible and "全额退款" in visible
    assert "F04" not in visible and "P-REF" not in visible                    # 审核人看不到编号
    assert ws.max_row == 1 + 1 + 2 + 1 + 2 + 1                                # RH-002 两条资料各一行；RT-X2 多一行追加问题
    overview = wb["知识库条目一览"]
    assert overview.max_row == 1 + len(ENTRIES)
    assert "不能（仅内部）" in [c.value for c in overview["D"]]               # 内部条目标明家长看不到


def test_import_defaults_mean_agree(tmp_path):
    xlsx = tmp_path / "审核.xlsx"
    retrieval.export(_rows()[:3], xlsx, ENTRIES)
    out, errors = retrieval.import_xlsx(xlsx, ENTRIES)
    assert errors == []
    assert [(r["id"], r["expected"], r["source"]) for r in out] == [
        ("RH-001", ["F04"], "handwritten"), ("RH-002", ["F20", "P-REF"], "handwritten"), ("RT-X1", [], "test_v1:X1")]


def test_import_applies_choices(tmp_path):
    xlsx = tmp_path / "审核.xlsx"
    retrieval.export(_rows(), xlsx, ENTRIES)
    # 行号：2 RH-001/F04，3 RH-002/F20，4 RH-002/P-REF，5 RT-X1/盲区，6 RT-X2/P-REF，7 RT-X2/追加问题，8 RH-005/盲区
    _fill(xlsx, [
        (2, {"verdict": "不能", "extra": "退费规则", "comment": "其实是问退费"}),   # 去掉 F04，补上退费规则
        (4, {"verdict": "部分能"}),
        (5, {"verdict": "其实有", "extra": "问答：可以退款吗"}),                  # 名称带类别前缀、不带问号也能识别
        (7, {"verdict": "算"}),
        (8, {"verdict": "删除此题"}),
    ])
    out, errors = retrieval.import_xlsx(xlsx, ENTRIES)
    assert errors == []
    got = {r["id"]: r for r in out}
    assert got["RH-001"]["expected"] == ["P-REF"] and got["RH-001"]["review"] == "其实是问退费"
    assert got["RH-002"]["expected"] == ["F20", "P-REF"]
    assert got["RT-X1"]["expected"] == ["F20"]
    assert got["RT-X2"]["expected"] == ["P-REF", "F04"] and "【请定夺】" not in got["RT-X2"]["notes"]
    assert "RH-005" not in got


def test_import_reports_problems(tmp_path):
    xlsx = tmp_path / "审核.xlsx"
    retrieval.export(_rows(), xlsx, ENTRIES)
    _fill(xlsx, [(2, {"verdict": "同意"}), (5, {"verdict": "其实有"}), (3, {"extra": "不存在的资料"})])
    _, errors = retrieval.import_xlsx(xlsx, ENTRIES)
    text = "\n".join(errors)
    assert "第 2 行" in text and "第 5 行" in text and "不存在的资料" in text
    assert "RT-X2" in text                                                     # 追加问题没填


def test_resolve_names():
    assert retrieval.resolve("退费规则、可以先试听吗", ENTRIES) == (["P-REF", "F04"], [])
    assert retrieval.resolve("【问答】可以退款吗？，F10", ENTRIES) == (["F20", "F10"], [])
    assert retrieval.resolve("退费", ENTRIES) == (["P-REF"], [])                # 唯一的包含匹配
    assert retrieval.resolve("游泳课", ENTRIES) == ([], ["游泳课"])


# ---------- 小模型意图模式 ----------
MAPPING = {"policy": ("policy", "faq"), "course": ("course", "faq"), "location": ("org", "campus")}


def pred(**kw):
    base = {"v": 1, "i": "policy", "i2": None, "q": "process", "u": 1, "t": "neutral", "s": [], "r": [], "h": False}
    return {**base, **kw}


def test_categories_from_gate():
    assert retrieval.categories_from(pred(), MAPPING, use_i2=False) == ("policy", "faq")
    assert retrieval.categories_from(pred(h=True), MAPPING, False) is None              # 转人工不检索
    assert retrieval.categories_from(pred(r=["medical"]), MAPPING, False) is None       # 医疗等风险不检索
    assert retrieval.categories_from(pred(r=["pii"]), MAPPING, False) == ("policy", "faq")   # 个人信息已脱敏，照常检索
    assert retrieval.categories_from(pred(q="statement"), MAPPING, False) is None       # 陈述、寒暄不检索
    assert retrieval.categories_from(pred(i="price"), MAPPING, False) is None           # 价格不检索
    assert retrieval.categories_from(None, MAPPING, False) is None                       # 输出无法解析


def test_categories_from_secondary_intent():
    p = pred(i="price", i2="policy", q="fact")                # "补课咋个算？9.9 元是单节还是包月？"
    assert retrieval.categories_from(p, MAPPING, use_i2=False) is None
    assert retrieval.categories_from(p, MAPPING, use_i2=True) == ("policy", "faq")
    both = pred(i="course", i2="location", q="fact")
    assert retrieval.categories_from(both, MAPPING, use_i2=True) == ("course", "faq", "org", "campus")


def test_load_and_match_predictions(tmp_path):
    f = tmp_path / "x.raw.jsonl"
    f.write_text('{"id": "TS0001", "output": "{\\"i\\": \\"policy\\"}"}\n{"id": "RH-001", "output": "不是 JSON"}\n',
                 encoding="utf-8")
    preds = retrieval.load_predictions([f])
    assert preds == {"TS0001": {"i": "policy"}, "RH-001": None}
    assert retrieval.prediction_of({"id": "RT-TS0001", "source": "test_v1:TS0001"}, preds) == (True, {"i": "policy"})
    assert retrieval.prediction_of({"id": "RH-001", "source": "handwritten"}, preds) == (True, None)
    assert retrieval.prediction_of({"id": "RH-002", "source": "handwritten"}, preds) == (False, None)


def test_model_input_only_handwritten():
    rows = [{"id": "RT-X", "query": "a", "source": "test_v1:X"}, {"id": "RH-001", "query": "能退钱吗", "source": "handwritten"}]
    out = retrieval.model_input(rows)
    assert [r["id"] for r in out] == ["RH-001"]
    system, user = out[0]["messages"]
    assert system["role"] == "system" and user["content"].startswith("顾问上一句：") and user["content"].endswith("\n家长这一句：能退钱吗")
