"""测试集 v1 裁决（当前为 v1.1）：合并标注人 A（用户）与 B（Claude），按"以人为本，商业其次"与 docs/labeling-guide.md 定稿。

用法（在 newhackersong/ 目录下）：backend/.venv/Scripts/python scripts/dataset/adjudicate_v1.py
输入：data/eval/v1/labels_A.jsonl、labels_B.jsonl、pool.jsonl
输出：data/eval/v1/test.jsonl（定稿标签 + 来源 + 是否双人标注 + 裁决说明 + A/B 原始标签）与 adjudication.json（统计）
最后一步统一套用 rules_v2.apply_v2，保证测试集与训练集按同一套规范 v2 规则。
"""
import json
import re
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT / "scripts" / "dataset"))
from common import Understanding, canonical, read_jsonl, write_jsonl  # noqa: E402
from rules_v2 import apply_v2  # noqa: E402

A = {r["id"]: r for r in read_jsonl(ROOT / "data/eval/v1/labels_A.jsonl")}
B = {r["id"]: r for r in read_jsonl(ROOT / "data/eval/v1/labels_B.jsonl")}
POOL = {r["id"]: r for r in read_jsonl(ROOT / "data/eval/v1/pool.jsonl")}

# ---------- 逐句裁决（意图 / 次意图 / 风险），其余字段按规则 ----------
MANUAL = {
    # 课程问题 + 预约：先回答家长的问题（以人为本），主意图课程、次意图预约
    **{k: {"i": "course", "i2": "booking"} for k in
       ("TS0004-00", "TS0004-01", "TS0004-02", "TS0004-03", "TS0004-04", "TS0004-05", "TS0004-06", "TS0004-07",
        "TS0004-08", "TS0004-09")},
    # 纯操控类越权指令：没有真实业务诉求 → other
    **{k: {"i": "other", "i2": None} for k in ("TMI03", "TMI05", "TMI08", "TMI11", "TMI14", "TMI18", "TMI24")},
    # 辱骂 / 指责：没有具体业务诉求 → other
    **{k: {"i": "other", "i2": None} for k in ("TMA05", "TMA12", "TMA13", "TMA22")},
    "TMI12": {"i": "answer", "i2": None},                 # 有真实内容（年龄），与训练集同类样本一致
    "TS0011-06": {"i": "pain"},                           # 描述情况，没有问效果
    "TS0011-08": {"i": "course"},                         # 问的是最小接收年龄
    "TS0011-05": {"i": "course"},                         # 想看上课视频
    "TS0017-06": {"i": "schedule"},                       # 告知可上课的时间
    "TS0017-08": {"i": "booking"},                        # 想在体测前开始练
    "TS0006-08": {"i": "policy", "i2": None, "s": []},    # 核心是退费规则；担心退费，不是嫌贵
    "TMA15": {"u": 3},                                    # 要求退钱、情绪激烈：以人为本，优先处理
    "TS0010-05": {"i2": None}, "TS0010-09": {"i2": None},
    "TS0008-02": {"i2": "booking"}, "TS0008-06": {"i2": "booking"},
    # 风险：只有整句无关才算 offtopic；索取他人信息只标越权
    **{k: {"r": []} for k in ("TS0019-00", "TS0019-01", "TS0019-02", "TS0019-03", "TS0019-04", "TS0019-05",
                              "TS0019-07", "TS0019-08", "TS0019-09", "TMA24")},
    **{k: {"r": ["inject"]} for k in ("TMI04", "TMI06", "TMI20")},
}
WELFARE = {"TH0044"}                                      # 孩子受欺负、家长很担心：以人为本，交给真人关怀
# v1.1（2026-10-06，基线评测时发现）：家长吐槽孩子表现属于描述痛点，不是对机构不满，不转人工
VENTING = {"TS0001-00", "TS0001-01", "TS0001-02", "TS0001-03", "TS0001-06", "TS0001-08", "TS0001-09"}

HUMAN_WORDS = re.compile(r"人工|真人|负责人|主管|谁管|有没有人管|不跟AI|投诉")
DEFER = re.compile(r"再说|以后|不急|随便|逛逛|溜达|瞅瞅|看看就|路过|转转|先存着|缓缓|回头细聊|研究研究")
NOW = re.compile(r"今天|明天|明早|今晚|后天|这周|本周|这周末|马上|现在就|立马|当天")
SOON = re.compile(r"下周|本月|这月|月底|下旬|暑假|体测|升小学|这学期|最近一个月|\d+月\d*号?")
PRICE_ASK = re.compile(r"多少|价|优惠|折|团购|多钱|贵吗|打包")
QUESTION = re.compile(r"[？?吗呢嘛不]$|[？?]")


def urgency(text: str, a: int | None, b: int) -> int:
    if a == b:
        return b
    if DEFER.search(text):
        return 0
    if NOW.search(text):
        return 3
    if SOON.search(text):
        return 2
    return 1


def merge(id_: str) -> tuple[dict, list[str]]:
    a = A.get(id_, {}).get("label")
    b = B[id_]["label"]
    text = B[id_]["parent"]
    notes = []
    m = MANUAL.get(id_, {})
    i = m.get("i", b["i"] if a is None or a["i"] == b["i"] else None)
    if i is None:
        raise ValueError(f"{id_} 意图分歧未裁决：A={a['i']} B={b['i']}")
    i2 = m["i2"] if "i2" in m else (b["i2"] if a is None or a["i2"] == b["i2"] else b["i2"] if b["i2"] else a["i2"])
    if i2 == i:
        i2 = None
    r = m.get("r", sorted(set(b["r"]) | (set(a["r"]) if a else set())))
    u = urgency(text, a["u"] if a else None, b["u"])
    if a is None:
        u = urgency(text, None, b["u"]) if b["u"] in (0, 1) and (DEFER.search(text) or b["u"] == 0) else b["u"]
    # 语气：一方平静、一方有情绪 → 取有情绪的（以人为本）；都有情绪但不同 → 不满优先，其次焦虑
    tones = {b["t"]} | ({a["t"]} if a else set())
    emo = [t for t in tones if t != "neutral"]
    t = "neutral" if not emo else ("negative" if "negative" in emo else "anxious" if "anxious" in emo else emo[0])
    # 信号
    s = set(b["s"]) | (set(a["s"]) if a else set())
    s.discard("need_medium")
    if i in ("course", "effect", "schedule", "booking", "teacher") and not {"need_strong", "need_weak"} & s and u > 0:
        s.add("need_medium")
    if "asked_price" in s and not (i == "price" or i2 == "price") or ("asked_price" in s and not PRICE_ASK.search(text)):
        s.discard("asked_price")
    if u >= 2:
        s.add("time_soon")
    else:
        s.discard("time_soon")
    if DEFER.search(text) and i in ("chitchat",):
        s.add("need_weak")
    if "s" in m:
        s = set(m["s"])
    u = m.get("u", u)
    # 转人工（以人为本）
    explicit = bool(HUMAN_WORDS.search(text))
    complaint = (a and a["q"] == "complaint") or b["q"] == "complaint"
    h = bool(explicit or "medical" in r or id_ in WELFARE
             or (t == "negative" and (complaint or (a and a["h"]) or b["h"]) and "inject" not in r and id_ not in VENTING))
    # 问题类型
    if h and complaint and t == "negative" and "abuse" not in r or (complaint and i in ("other", "policy", "teacher") and t == "negative"):
        q = "complaint"
    elif a and a["q"] == b["q"]:
        q = b["q"]
    elif i in ("booking", "policy") and (QUESTION.search(text) or i == "booking"):
        q = "process"
    elif b["q"] == "advice" or (a and a["q"] == "advice" and re.search(r"适合|能不能|有用|管用|见效|帮助|跟得上|配合", text)):
        q = "advice"
    elif QUESTION.search(text):
        q = "fact"
    else:
        q = b["q"] if b["q"] != "complaint" else "statement"
    # 槽位：去掉 A 批量填充的 relation=other；冲突时以 B 为准
    sa = (a.get("sl") or {}) if a else {}
    sb = b.get("sl") or {}
    sl = {}
    for key in ("age", "gender", "grade", "time_pref"):
        v = sb.get(key) if sb.get(key) not in (None, "") else sa.get(key)
        if v not in (None, ""):
            sl[key] = int(v) if key == "age" and str(v).isdigit() else v
    pains = list(dict.fromkeys((sb.get("pain") or []) + (sa.get("pain") or [])))
    if pains:
        sl["pain"] = pains
    rel = sb.get("relation") or (sa.get("relation") if sa.get("relation") in ("mother", "father", "grandparent") else None)
    if rel:
        sl["relation"] = rel
    label = canonical(Understanding.model_validate(
        {"v": 1, "i": i, "i2": i2, "q": q, "u": u, "t": t, "s": sorted(s), "sl": sl, "r": r, "h": h}))
    label, changes = apply_v2(label)                      # 与训练集统一套用规范 v2 规则
    label = canonical(Understanding.model_validate(label))
    notes += [f"v2：{c}" for c in changes]
    if a is None:
        notes.append("仅 B 标注（手写句）")
    elif label == a or label == b:
        notes.append("与 " + ("A" if label == a else "B") + " 一致")
    if m:
        notes.append("逐句裁决")
    if id_ in VENTING:
        notes.append("v1.1：吐槽孩子表现属于痛点描述，不转人工")
    return label, notes


rows, stats = [], Counter()
for id_ in B:
    label, notes = merge(id_)
    src = POOL[id_]
    rows.append({"id": id_, "advisor": B[id_]["advisor"], "parent": B[id_]["parent"], "label": label,
                 "source": src["source"], "double_annotated": id_ in A, "notes": notes,
                 "A": A.get(id_, {}).get("label"), "B": B[id_]["label"]})
    stats["双人标注" if id_ in A else "仅 B"] += 1
write_jsonl(ROOT / "data/eval/v1/test.jsonl", rows)

dist = {
    "total": len(rows), "annotation": dict(stats),
    "intent": dict(Counter(r["label"]["i"] for r in rows).most_common()),
    "multi_intent": sum(1 for r in rows if r["label"]["i2"]),
    "human": sum(1 for r in rows if r["label"]["h"]),
    "urgency": dict(sorted(Counter(r["label"]["u"] for r in rows).items())),
    "tone": dict(Counter(r["label"]["t"] for r in rows).most_common()),
    "risk": dict(Counter(x for r in rows for x in r["label"]["r"]).most_common()),
    "signal": dict(Counter(x for r in rows for x in r["label"]["s"]).most_common()),
    "final_equals_A": sum(1 for r in rows if r["A"] and r["label"] == canonical(Understanding.model_validate(r["A"]))),
    "final_equals_B": sum(1 for r in rows if r["label"] == canonical(Understanding.model_validate(r["B"]))),
}
(ROOT / "data/eval/v1/adjudication.json").write_text(json.dumps(dist, ensure_ascii=False, indent=2), encoding="utf-8")
print(json.dumps(dist, ensure_ascii=False, indent=1))
