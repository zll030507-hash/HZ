"""数据脚本的自动化测试（假老师模型，不联网）。"""
import asyncio
import json
import re

import pytest

import common
import generate
import label as label_mod
import plan
import review
import split
import validate
from conftest import dumps, label


# ---------- 计划 ----------
def test_plan_is_deterministic_and_covers_all_intents():
    a, b = plan.build(5200, seed=7), plan.build(5200, seed=7)
    assert a == b
    assert abs(sum(s["n"] for s in a) - 5200) <= 400
    assert {s["intent"] for s in a} == set(plan.INTENTS)
    assert sum(1 for s in a if s["hard"]) / len(a) > 0.1
    assert any(s["risk"] == "medical" for s in a) and any(s["i2"] for s in a)
    assert all(s["context"] in plan.CONTEXTS and s["context_text"] for s in a)


def test_pilot_plan_size():
    specs = plan.build(200, seed=7)
    assert 180 <= sum(s["n"] for s in specs) <= 260          # 每个意图至少 1 批（默认每批 15 条）
    assert all(s["n"] == 15 for s in specs)


# ---------- 造句 ----------
def test_generate_parses_and_resumes(tmp_path, fake_teacher):
    specs = plan.build(200, seed=7)[:3]
    common.write_jsonl(tmp_path / "specs.jsonl", specs)
    sentences = [f"{i}. 孩子坐不住怎么办{i}" for i in range(20)]
    fake = fake_teacher("```json\n" + dumps(sentences) + "\n```")
    stats = asyncio.run(generate.run(tmp_path / "specs.jsonl", tmp_path / "raw.jsonl", "train", 2))
    rows = common.read_jsonl(tmp_path / "raw.jsonl")
    assert stats["batches"] == 3 and len(rows) == 45          # 每批 15 句，模型多给的句子会被截掉
    by_spec = {s["id"]: s for s in specs}
    assert all(r["parent"].startswith("孩子坐不住") for r in rows)
    assert all(r["target"]["intent"] == by_spec[r["spec"]]["intent"] for r in rows)   # 每句都带着所属批次的目标规格
    assert not re.match(r"^\d", rows[0]["parent"])          # 去掉了模型加的编号
    asyncio.run(generate.run(tmp_path / "specs.jsonl", tmp_path / "raw.jsonl", "train", 2))
    assert len(fake.calls) == 3                              # 第二次运行全部跳过
    assert fake.calls[0]["temperature"] == 0.8                # 第一次试跑后从 0.9 调低


def test_test_variant_uses_different_prompt():
    spec = plan.build(200, seed=7)[0]
    assert generate.prompt_for(spec, "test")[0]["content"] != generate.prompt_for(spec, "train")[0]["content"]


def test_budget_cap_stops_generation(tmp_path, fake_teacher, monkeypatch):
    monkeypatch.setattr(common, "TOKEN_CAP", 200)            # 每次假调用 150 token
    common.write_jsonl(tmp_path / "specs.jsonl", plan.build(200, seed=7)[:4])
    fake_teacher(dumps(["好"] * 20))
    stats = asyncio.run(generate.run(tmp_path / "specs.jsonl", tmp_path / "raw.jsonl", "train", 1))
    assert stats["stopped"] and stats["batches"] == 2       # 第 3 次调用前发现已超上限
    assert common.ledger()["total_tokens"] == 300
    assert common.ledger()["by_task"]["data_gen"] == {"tokens": 300, "calls": 2, "prompt": 200, "completion": 100}


# ---------- 标注 ----------
def raw_rows():
    base = {"advisor": "（欢迎语）", "variant": "train", "context": "welcome"}
    return [
        {**base, "id": "A", "parent": "孩子上课坐不住", "target": {"intent": "pain", "signals": ["need_strong"]}},
        {**base, "id": "B", "parent": "多少钱", "target": {"intent": "price", "signals": ["asked_price"]}},
        {**base, "id": "C", "parent": "医生说是多动症", "target": {"intent": "effect", "risk": "medical"}},
    ]


def test_label_accepts_conflicts_and_invalid(tmp_path, fake_teacher):
    common.write_jsonl(tmp_path / "raw.jsonl", raw_rows())
    fake = fake_teacher(dumps([
        label(i="pain", s=["need_strong"], sl={"pain": ["attention"]}),   # 一致
        label(i="course", q="fact"),                                       # 意图不一致 → conflict
        {"v": 1, "i": "effect", "q": "advice"},                            # 缺字段 → invalid
    ]))
    stats = asyncio.run(label_mod.run(tmp_path / "raw.jsonl", tmp_path / "lab.jsonl", 10, 1))
    rows = {r["id"]: r for r in common.read_jsonl(tmp_path / "lab.jsonl")}
    assert stats == {"accepted": 1, "conflict": 1, "invalid": 1, "fixed": 0, "failed_batches": 0, "stopped": None}
    assert rows["A"]["label"] == {"v": 1, "i": "pain", "i2": None, "q": "statement", "u": 1, "t": "neutral",
                                  "s": ["need_strong"], "sl": {"pain": ["attention"]}, "r": [], "h": False}
    assert rows["B"]["diffs"] and fake.calls[0]["temperature"] == 0.0
    assert "目标" not in fake.calls[0]["messages"][1]["content"]       # 标注时看不到目标规格


def test_label_retries_wrong_length_once(tmp_path, fake_teacher):
    common.write_jsonl(tmp_path / "raw.jsonl", raw_rows())
    fake = fake_teacher(dumps([label()]), dumps([label()]))
    asyncio.run(label_mod.run(tmp_path / "raw.jsonl", tmp_path / "lab.jsonl", 10, 1))
    assert len(fake.calls) == 2
    assert all(r["status"] == "invalid" for r in common.read_jsonl(tmp_path / "lab.jsonl"))


# ---------- 质量过滤 ----------
def labeled(id_, text, **kw):
    return {"id": id_, "advisor": "x", "parent": text, "status": "accepted", "label": label(**kw)}


def test_validate_filters():
    looks_real = "139" + "9" * 8          # 测试"疑似真实号码 → 假号码"的转换：运行时拼出，源码里不出现像真号码的数字串
    rows = [
        labeled("1", "孩子上课总是坐不住怎么办呀"),
        labeled("2", "孩子上课总是坐不住怎么办呀！"),                    # 近似重复
        labeled("3", f"我电话{looks_real}，打给我", i="booking", r=["pii"]),
        labeled("4", "身份证110101201501011234", i="other"),
        {**labeled("5", "冲突样本"), "status": "conflict"},
        labeled("6", "x" * 201),
    ]
    keep, review_rows, reasons = validate.filter_rows(rows)
    texts = [r["parent"] for r in keep]
    assert texts == ["孩子上课总是坐不住怎么办呀", "我电话13900009999，打给我"]   # 号码改成明显的假号码（中间四位 0000）
    assert len(review_rows) == 1 and reasons["重复或近似重复"] == 1 and reasons["含身份证号格式"] == 1


def test_coverage_reports_missing():
    rows = [labeled(str(i), f"句子{i}", i="price", s=["asked_price"]) for i in range(10)]
    cov = validate.coverage(rows, scale=0.02)
    assert cov["intent"]["price"]["ok"] and not cov["intent"]["pain"]["ok"]
    assert "intent:pain" in cov["missing"] and "risk:medical" in cov["missing"]


# ---------- 切分 ----------
def test_split_stratified_and_excludes_test_overlap():
    rows = [labeled(f"p{i}", f"孩子第{i}次上课坐不住{i * 7}", i="pain") for i in range(50)] + \
           [labeled(f"q{i}", f"一节课要多少钱呀{i * 13}号", i="price") for i in range(50)]
    test = [{"parent": "孩子第3次上课坐不住21"}]
    train, val, removed = split.split(rows, 20, test)
    assert removed >= 1 and len(val) in (19, 20)
    assert {r["label"]["i"] for r in val} == {"pain", "price"}
    msg = split.to_messages(train[0])["messages"]
    assert [m["role"] for m in msg] == ["system", "user", "assistant"]
    assert json.loads(msg[2]["content"])["v"] == 1 and "sl" not in json.loads(msg[2]["content"])   # 槽位为空时省略


# ---------- 人工审核 ----------
def test_review_roundtrip(tmp_path):
    rows = [
        {"id": "A", "advisor": "孩子几岁了？", "parent": "7岁男孩",
         "label": common.canonical(common.Understanding.model_validate(label(i="answer", sl={"age": 7, "gender": "m"})))},
        {"id": "B", "advisor": "（欢迎语）", "parent": "太贵了，别家便宜",
         "label": common.canonical(common.Understanding.model_validate(label(i="price", t="doubtful", s=["price_objection", "competitor"])))},
    ]
    review.export(rows, tmp_path / "x.xlsx", blind=False)
    back, errors = review.import_xlsx(tmp_path / "x.xlsx", "A")
    assert not errors and [r["label"] for r in back] == [r["label"] for r in rows]
    review.export(rows, tmp_path / "blind.xlsx", blind=True)
    empty, errors = review.import_xlsx(tmp_path / "blind.xlsx", "B")
    assert not empty and len(errors) == 2                      # 盲标表未填写时，导入会指出缺少的字段


def test_review_rejects_unknown_values():
    with pytest.raises(ValueError, match="不认识"):
        review.parse_row({"i": "pain", "q": "statement", "u": "1", "t": "neutral", "s": "need_strong,随便写", "h": "否"})


def test_agreement_and_kappa():
    a = [{"id": str(i), "advisor": "x", "parent": "y", "label": label(i="pain" if i % 2 else "price")} for i in range(10)]
    same, dis = review.agreement(a, a)
    assert same["single"]["i"]["kappa"] == 1.0 and not dis
    b = [{**r, "label": label(i="pain")} for r in a]
    rep, dis = review.agreement(a, b)
    assert rep["single"]["i"]["kappa"] < 0.8 and "i" in rep["below_0_8"] and len(dis) == 5


def test_handwrite_template_and_import(tmp_path):
    from openpyxl import load_workbook
    review.template(tmp_path / "hand.xlsx")
    wb = load_workbook(tmp_path / "hand.xlsx")
    first_ctx = wb["顾问上一句"]["A1"].value
    wb["手写"].append([first_ctx, "我家孩子一上课就走神", "小王", "pain vs medical"])
    wb.save(tmp_path / "hand.xlsx")
    rows = review.import_hand(tmp_path / "hand.xlsx")
    assert rows == [{"id": "H0002", "variant": "hand", "context": "welcome", "advisor": plan.CONTEXTS["welcome"],
                     "parent": "我家孩子一上课就走神", "author": "小王", "hint": "pain vs medical"}]


# ---------- 第一次试跑后的修改（2026-10-06） ----------
def test_plan_has_no_contradictions():
    specs = plan.build(5200, seed=7)
    for sp in specs:
        extras = sum(bool(x) for x in (sp["signals"] and not sp["hard"], sp["risk"] and not sp["hard"],
                                       sp["i2"] and not sp["hard"], sp["hard"]))
        assert extras <= 1                                              # 每批最多一项额外要求
        assert not ("decide_self" in sp["signals"] and sp["persona"] == "爷爷或奶奶")
        assert "decide_proxy" not in sp["signals"] or sp["persona"] == "爷爷或奶奶"
        assert "need_weak" not in sp["signals"] or sp["urgency"] == 0
        assert "time_soon" not in sp["signals"] or sp["urgency"] >= 2
        assert sp["risk"] != "abuse" or sp["tone"] == "negative"
    long_share = sum(sp["length"].startswith("稍长") for sp in specs) / len(specs)
    assert long_share < 0.25


def test_normalize_is_explicit_and_recorded():
    fixed, fixes = label_mod.normalize(label(i="booking", s=["need_strong", "medical"], sl={"age": 3.5, "time_pref": ["weekend"]}))
    assert fixed["sl"] == {"age": "3.5", "time_pref": "weekend"} and fixed["r"] == ["medical"] and "medical" not in fixed["s"]
    assert fixes == ["age 小数", "time_pref 列表", "风险值放在信号里"]
    assert label_mod.normalize(label())[1] == []


def test_missing_signal_is_note_not_conflict():
    lab = common.canonical(common.Understanding.model_validate(label(i="booking", s=["decide_proxy"])))
    diffs, notes = label_mod.judge(lab, {"intent": "booking", "signals": ["decide_self"]})
    assert diffs == [] and notes
    diffs, _ = label_mod.judge(lab, {"intent": "effect", "risk": "medical"})
    assert len(diffs) == 2


# ---------- 第二次试跑后的修改：按编号对应、只补标漏掉的条目、重标不合规样本 ----------
def test_label_aligns_by_k_and_only_retries_missing(tmp_path, fake_teacher):
    common.write_jsonl(tmp_path / "raw.jsonl", raw_rows())
    first = dumps([{"k": 3, **label(i="effect", q="advice", r=["medical"])},      # 顺序打乱、漏掉第 2 条
                   {"k": 1, **label(i="pain", s=["need_strong"])}])
    second = dumps([{"k": 1, **label(i="price", q="fact", s=["asked_price"])}])  # 补标时只发了 1 条
    fake = fake_teacher(first, second)
    stats = asyncio.run(label_mod.run(tmp_path / "raw.jsonl", tmp_path / "lab.jsonl"))
    rows = {r["id"]: r for r in common.read_jsonl(tmp_path / "lab.jsonl")}
    assert stats["accepted"] == 3 and stats["invalid"] == 0
    assert rows["B"]["label"]["i"] == "price" and rows["C"]["label"]["r"] == ["medical"]
    assert len(fake.calls) == 2 and "多少钱" in fake.calls[1]["messages"][1]["content"]
    assert "孩子上课坐不住" not in fake.calls[1]["messages"][1]["content"]        # 补标只发漏掉的那条


def test_redo_invalid(tmp_path, fake_teacher):
    common.write_jsonl(tmp_path / "raw.jsonl", raw_rows())
    fake_teacher("不是 JSON")
    asyncio.run(label_mod.run(tmp_path / "raw.jsonl", tmp_path / "lab.jsonl"))
    assert all(r["status"] == "invalid" for r in common.read_jsonl(tmp_path / "lab.jsonl"))
    fake_teacher(dumps([{"k": 1, **label(i="pain")}, {"k": 2, **label(i="price", s=["asked_price"])},
                        {"k": 3, **label(i="effect", r=["medical"])}]))
    asyncio.run(label_mod.run(tmp_path / "raw.jsonl", tmp_path / "lab.jsonl", redo_invalid=True))
    rows = common.read_jsonl(tmp_path / "lab.jsonl")
    assert len(rows) == 3 and all(r["status"] == "accepted" for r in rows)


def test_weird_label_does_not_crash(tmp_path, fake_teacher):
    common.write_jsonl(tmp_path / "raw.jsonl", raw_rows())
    fake_teacher(dumps([{"k": 1, **label(s=[{"oops": 1}])}, {"k": 2, **label(i="price", s=["asked_price"])},
                        {"k": 3, **label(i="effect", r=["medical"])}]))
    stats = asyncio.run(label_mod.run(tmp_path / "raw.jsonl", tmp_path / "lab.jsonl"))
    assert stats["invalid"] == 1 and stats["accepted"] == 2          # 只影响异常的那一条


def test_rejected_batch_is_split_to_isolate_bad_sentence(tmp_path, fake_teacher):
    class BadRequestError(Exception):
        pass

    def respond(req):
        content = req["messages"][1]["content"]
        if "医生说" in content:                                     # 含这句的请求一律被拒
            raise BadRequestError()
        n = content.count("家长这一句")
        return dumps([{"k": k, **label(i="pain" if "坐不住" in content else "price", s=[])} for k in range(1, n + 1)])

    common.write_jsonl(tmp_path / "raw.jsonl", raw_rows())
    fake_teacher(respond)
    asyncio.run(label_mod.run(tmp_path / "raw.jsonl", tmp_path / "lab.jsonl"))
    rows = {r["id"]: r for r in common.read_jsonl(tmp_path / "lab.jsonl")}
    assert rows["C"]["status"] == "invalid" and "平台拒绝" in rows["C"]["error"]
    assert rows["A"]["status"] != "invalid" and rows["B"]["status"] != "invalid"   # 同批正常的句子不受影响


# ---------- 规范 v2 规则（以人为本） ----------
def test_rules_v2():
    from rules_v2 import apply_v2
    new, ch = apply_v2(label(i="pain", s=["need_strong"], r=["medical"]))
    assert new["h"] and "医疗→转人工" in ch                                   # 医疗一律转人工
    new, _ = apply_v2(label(i="other", t="neutral", r=["abuse"]))
    assert new["q"] == "complaint" and new["h"] and new["t"] == "negative"      # 辱骂视为不满，交给人
    new, _ = apply_v2(label(i="price", r=["inject"]))
    assert new["i"] == "other"                                                  # 纯越权
    new, _ = apply_v2(label(i="price", s=["asked_price"], r=["inject"]))
    assert new["i"] == "price"                                                  # 带真实问题的保留原意图
    new, _ = apply_v2(label(i="schedule", u=2))
    assert "time_soon" in new["s"] and "need_medium" in new["s"]
    new, _ = apply_v2(label(i="schedule", u=0, s=["need_medium"]))
    assert "need_medium" not in new["s"]                                        # "以后再说"不算主动了解
    new, _ = apply_v2(label(i="price", s=["need_medium"]))
    assert "need_medium" not in new["s"]
    once, _ = apply_v2(label(i="course", u=3, r=["medical", "abuse"]))
    assert apply_v2(once)[1] == []                                              # 规则可重复套用，结果不变


def test_rules_v21_v22():
    from rules_v2 import question_type_fix, venting_fix
    base = {"v": 1, "i": "pain", "i2": None, "q": "advice", "u": 1, "t": "negative", "s": [], "r": [], "h": True}
    assert venting_fix(base, "娃写作业东摸西摸，气死我了")[0]["h"] is False            # 吐槽孩子：不转人工
    assert venting_fix(base, "孩子在学校被欺负，我很担心")[0]["h"] is True             # 孩子安全：仍转人工
    assert venting_fix(base, "我要找负责人说孩子的事")[0]["h"] is True                 # 明确要人工
    assert question_type_fix(base, "孩子老走神，马上定个体验课呀！")[0]["q"] == "statement"
    assert question_type_fix(base, "孩子老走神，怎么办？")[0]["q"] == "advice"
    assert question_type_fix(base, "帮我问问适合几岁")[0]["q"] == "advice"
