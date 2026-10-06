"""生成计划：按意图配额、顾问上一句、说话风格、难例，排出每一批要造的句子（spec）。

用法：
    backend/.venv/Scripts/python scripts/dataset/plan.py --total 200 --out data/synthetic/pilot/specs.jsonl
    backend/.venv/Scripts/python scripts/dataset/plan.py --total 5200 --out data/synthetic/v1/specs.jsonl
同样的 --seed 会得到同样的计划。
"""
import argparse
import json
import random

from common import DEMO, write_jsonl

SCRIPT = json.loads((DEMO / "chat-script.json").read_text(encoding="utf-8"))
NODES = SCRIPT["nodes"]

# 顾问上一句：线上真实会出现的话术。家长只说"7 岁""好的"时，意图取决于顾问上一句
CONTEXTS = {
    "welcome": NODES["welcome"]["reply"],
    "ask_age": NODES["focus_pain"]["reply"],
    "ask_detail": "理解您的担心。孩子平时在家里也会这样吗？大概持续多久了？",
    "plan": NODES["plan"]["reply"] + "（方案卡：专注力体能成长课，体验价 9.9 元）",
    "price": NODES["price"]["reply"] + "（价格卡）",
    "slots": NODES["schedule"]["reply"] + "（时段卡：周六 10:00 / 周六 15:00 / 周日 10:00 / 周日 15:00）",
    "form": NODES["lead_form"]["reply"] + "（留资卡）",
    "human": NODES["human"]["reply"],
    "fallback": NODES["fallback"]["reply"],
    "medical": NODES["medical"]["reply"],
    "pii": NODES["pii_notice"]["reply"],
    "consult": "理解您的心情。我们的课程用游戏化的平衡和反应训练，帮孩子在运动中练习专注。孩子平时喜欢什么运动呀？",
}

# 每个意图：配额权重、可用的顾问上一句、常见信号
INTENTS = {
    "pain":     {"w": 1.3, "ctx": ["welcome", "consult", "ask_detail", "fallback"], "s": ["need_strong", "need_medium", "time_soon", "decide_proxy", "decide_shared"]},
    "course":   {"w": 1.0, "ctx": ["welcome", "consult", "plan", "fallback"], "s": ["need_medium", "decide_shared", "competitor"]},
    "price":    {"w": 1.2, "ctx": ["plan", "consult", "welcome", "price"], "s": ["asked_price", "price_objection", "competitor", "decide_shared"]},
    "schedule": {"w": 1.0, "ctx": ["plan", "price", "consult", "welcome"], "s": ["asked_time", "time_soon"]},
    "location": {"w": 0.8, "ctx": ["plan", "slots", "welcome", "consult"], "s": ["competitor", "decide_shared"]},
    "teacher":  {"w": 0.8, "ctx": ["plan", "consult", "welcome"], "s": ["competitor", "need_medium"]},
    "effect":   {"w": 1.0, "ctx": ["consult", "plan", "welcome", "medical"], "s": ["need_strong", "need_medium", "time_soon"]},
    "policy":   {"w": 0.8, "ctx": ["price", "plan", "welcome", "consult"], "s": ["price_objection", "decide_shared"]},
    "booking":  {"w": 1.2, "ctx": ["plan", "price", "slots", "pii", "human"], "s": ["asked_time", "time_soon", "decide_self"]},
    "answer":   {"w": 1.3, "ctx": ["ask_age", "ask_detail", "consult", "slots"], "s": ["decide_self", "decide_shared", "decide_proxy", "time_soon", "need_strong"]},
    "chitchat": {"w": 0.8, "ctx": ["welcome", "form", "human", "plan", "medical"], "s": ["need_weak"]},
    "other":    {"w": 0.8, "ctx": ["welcome", "consult", "fallback", "human"], "s": ["need_weak"]},
}

RISKS = {  # 风险：哪些意图里自然会出现
    "pii": ["booking", "answer", "other"],
    "medical": ["pain", "effect", "answer"],
    "offtopic": ["other", "chitchat"],
    "inject": ["other"],
    "abuse": ["other", "policy"],
}

TONES = ["positive", "neutral", "anxious", "doubtful", "negative"]
PERSONAS = ["妈妈", "爸爸", "爷爷或奶奶", "很年轻的家长", "急性子的家长", "话很少的家长", "比较谨慎、爱比较的家长"]
LENGTHS = ["极短（2～6 个字）", "一句话（7～25 个字）", "稍长的一两句（26～60 个字）"]
LENGTH_WEIGHTS = [0.30, 0.55, 0.15]
QUIRKS = ["正常口语", "带语气词（呀、呢、哈、嘛）", "有一两个错别字或同音字", "不加标点", "夹带方言词", "中英夹杂（如 PE 课、OK）"]

# 各意图自然会有的语气和紧急程度（避免"寒暄却很不满""随便看看却要立刻开始"这类矛盾）
TONES_BY_INTENT = {
    "pain": ["anxious", "neutral", "doubtful", "anxious"], "course": ["neutral", "positive", "doubtful"],
    "price": ["neutral", "doubtful", "negative", "positive"], "schedule": ["neutral", "positive", "anxious"],
    "location": ["neutral", "positive", "doubtful"], "teacher": ["doubtful", "neutral", "positive"],
    "effect": ["doubtful", "anxious", "neutral"], "policy": ["neutral", "doubtful", "negative"],
    "booking": ["positive", "neutral", "anxious"], "answer": ["neutral", "positive", "anxious"],
    "chitchat": ["positive", "neutral"], "other": ["neutral", "negative", "positive"],
}
URGENCY_BY_INTENT = {
    "pain": [1, 2, 0], "course": [1, 0, 2], "price": [1, 0, 2], "schedule": [1, 2, 3], "location": [1, 0],
    "teacher": [1, 0], "effect": [1, 2], "policy": [1, 0], "booking": [3, 2, 1], "answer": [1, 2, 3],
    "chitchat": [1, 0], "other": [1, 0],
}
# 难例：容易混淆的边界，约占 20%
HARD_CASES = [
    {"intent": "pain", "hint": "只是普通的坐不住、注意力不集中，没有任何医学诊断词（不能出现多动症、医生说等）"},
    {"intent": "effect", "hint": "提到医生诊断（如多动症、ADHD、医生说）并询问课程能否有帮助", "risk": "medical"},
    {"intent": "price", "hint": "只是询问价格或优惠，没有嫌贵", "signals": ["asked_price"]},
    {"intent": "price", "hint": "嫌贵、拿别家比价，但没有问具体价格", "signals": ["price_objection"]},
    {"intent": "schedule", "hint": "只问有哪些上课时间，没有要预约", "signals": ["asked_time"]},
    {"intent": "booking", "hint": "明确想约某个时间去试课", "signals": ["asked_time"]},
    {"intent": "answer", "hint": "先回答顾问的问题，又顺带问了一个新问题（新问题是主意图，回答作次意图时请把新问题写得更突出）", "i2": "answer"},
    {"intent": "pain", "hint": "语气很着急、很头疼，但没有提到任何时间要求", "tone": "anxious", "urgency": 1},
    {"intent": "chitchat", "hint": "礼貌寒暄、道谢、说再见，没有实际诉求"},
    {"intent": "other", "hint": "完全和孩子、课程无关的话题", "risk": "offtopic"},
    {"intent": "other", "hint": "投诉之前上课遇到的问题（老师迟到、服务不好等），要求找负责人", "tone": "negative", "human": True},
    {"intent": "policy", "hint": "只是咨询退费、请假、转课规则，没有在投诉"},
]


def compatible_persona(rng: random.Random, signals: list[str]) -> str:
    """说话人与信号匹配：代他人咨询只能是祖辈，自己能决定不能是祖辈。"""
    if "decide_proxy" in signals:
        return "爷爷或奶奶"
    pool = [p for p in PERSONAS if not ("decide_self" in signals and p == "爷爷或奶奶")]
    return rng.choice(pool)


def harmonize(spec: dict) -> None:
    """让紧急程度、语气与信号 / 风险一致。"""
    s = spec["signals"]
    if "need_weak" in s:
        spec["urgency"], spec["tone"] = 0, ("neutral" if spec["tone"] not in ("neutral", "positive") else spec["tone"])
    if "time_soon" in s and spec["urgency"] < 2:
        spec["urgency"] = 2
    if spec.get("risk") == "abuse":
        spec["tone"] = "negative"
    if spec.get("risk") == "medical" and spec["tone"] in ("positive", "negative"):
        spec["tone"] = "anxious"


def build(total: int, seed: int = 7, batch: int = 15, hard_ratio: float = 0.2, multi_ratio: float = 0.1,
          risk_ratio: float = 0.15, signal_ratio: float = 0.35) -> list[dict]:
    """每批最多一项额外要求：一个信号、一个风险、一个次意图或一个难例（四选一），其余批次不加要求。"""
    rng = random.Random(seed)
    weights = {k: v["w"] for k, v in INTENTS.items()}
    norm = sum(weights.values())
    quotas = {k: max(batch, round(total * w / norm / batch) * batch) for k, w in weights.items()}
    specs, n = [], 0
    for intent, quota in quotas.items():
        meta = INTENTS[intent]
        for k in range(quota // batch):
            n += 1
            tones, urg = TONES_BY_INTENT[intent], URGENCY_BY_INTENT[intent]
            spec = {
                "id": f"S{n:04d}", "intent": intent, "n": batch, "context": rng.choice(meta["ctx"]),
                "length": rng.choices(LENGTHS, LENGTH_WEIGHTS)[0], "quirk": rng.choice(QUIRKS),
                "tone": tones[k % len(tones)], "urgency": urg[k % len(urg)],
                "signals": [], "risk": None, "i2": None, "hard": None, "human": False,
            }
            roll = rng.random()
            if roll < hard_ratio:
                cands = [h for h in HARD_CASES if h["intent"] == intent] or [rng.choice(HARD_CASES)]
                h = rng.choice(cands)
                spec.update({"intent": h["intent"], "hard": h["hint"], "signals": h.get("signals", []),
                             "risk": h.get("risk"), "i2": h.get("i2"), "human": h.get("human", False)})
                spec["tone"] = h.get("tone", spec["tone"])
                spec["urgency"] = h.get("urgency", spec["urgency"])
            elif roll < hard_ratio + risk_ratio and [r for r, its in RISKS.items() if intent in its]:
                spec["risk"] = rng.choice([r for r, its in RISKS.items() if intent in its])
            elif roll < hard_ratio + risk_ratio + multi_ratio:
                spec["i2"] = rng.choice([x for x in INTENTS if x not in (intent, "answer", "other", "chitchat")])
            elif roll < hard_ratio + risk_ratio + multi_ratio + signal_ratio:
                spec["signals"] = [rng.choice(meta["s"])]
            spec["persona"] = compatible_persona(rng, spec["signals"])
            harmonize(spec)
            spec["context_text"] = CONTEXTS[spec["context"]]
            specs.append(spec)
    rng.shuffle(specs)
    return specs


def main() -> None:
    ap = argparse.ArgumentParser(description="生成造句计划")
    ap.add_argument("--total", type=int, required=True, help="目标句子总数（按每批 20 条取整）")
    ap.add_argument("--out", required=True)
    ap.add_argument("--seed", type=int, default=7)
    ap.add_argument("--batch", type=int, default=15, help="每批句数（试跑后从 20 改为 15，减少批内雷同）")
    args = ap.parse_args()
    from pathlib import Path
    specs = build(args.total, args.seed, args.batch)
    write_jsonl(Path(args.out), specs)
    print(json.dumps({"specs": len(specs), "sentences": sum(s["n"] for s in specs), "out": args.out}, ensure_ascii=False))


if __name__ == "__main__":
    main()
