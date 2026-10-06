"""标注规范 v2 的确定性规则（docs/labeling-guide.md 第八节）。测试集裁决与训练集修正共用，保证两边标准一致。

原则：以人为本，商业其次——真正需要人的家长一定交给人，宁可多体察一点家长的情绪。
输出格式（v 字段）仍为 1；v2 指规范内容的版本。
"""
import re

NEED_MEDIUM_INTENTS = {"course", "effect", "schedule", "booking", "teacher"}
GENUINE_SIGNALS = {"asked_price", "asked_time", "need_strong", "need_medium", "price_objection", "time_soon"}


def apply_v2(label: dict) -> tuple[dict, list[str]]:
    """对一条（规范 v1 标注的）标签应用 v2 规则，返回（新标签，改动说明）。不修改传入的对象。"""
    d = {**label, "s": list(label["s"]), "r": list(label["r"])}
    changes = []
    s = set(d["s"])

    # 1. 医疗相关一律转人工（v1 只在追问疗效时转）
    if "medical" in d["r"] and not d["h"]:
        d["h"] = True
        changes.append("医疗→转人工")

    # 2. 带辱骂的话视为表达不满：问题类型记为投诉，并转人工
    if "abuse" in d["r"] and (d["q"] != "complaint" or not d["h"]):
        d["q"], d["h"] = "complaint", True
        if d["t"] != "negative":
            d["t"] = "negative"
        changes.append("辱骂→投诉并转人工")

    # 3. 纯操控类越权指令（没有真实业务内容）意图记为 other
    if "inject" in d["r"] and d["i"] not in ("other", "answer") and not (GENUINE_SIGNALS & s):
        d["i"], d["i2"] = "other", None
        changes.append("纯越权→other")

    # 4. 紧急程度与"近期"信号保持一致：u≥2 才有 time_soon
    if d["u"] >= 2 and "time_soon" not in s:
        s.add("time_soon")
        changes.append("u≥2 补 time_soon")
    elif d["u"] < 2 and "time_soon" in s:
        s.discard("time_soon")
        changes.append("u<2 去 time_soon")

    # 5. "主动了解课程"只用于课程 / 效果 / 时间 / 预约 / 师资类询问，且没有具体痛点、不是"以后再说"
    want = d["i"] in NEED_MEDIUM_INTENTS and not ({"need_strong", "need_weak"} & s) and d["u"] > 0
    if want and "need_medium" not in s:
        s.add("need_medium")
        changes.append("补 need_medium")
    elif not want and "need_medium" in s:
        s.discard("need_medium")
        changes.append("去 need_medium")

    order = [x for x in label["s"] if x in s] + sorted(s - set(label["s"]))
    d["s"] = order
    return d, changes


HUMAN_WORDS = re.compile(r"人工|真人|负责人|主管|谁管|有没有人管|不跟AI|投诉")
WELFARE_WORDS = re.compile(r"欺负|霸凌|打他|打她|被打|推倒|孤立|排挤|自残|抑郁|不想活|轻生")   # 孩子安全 / 心理危机：以人为本，仍交给真人


def venting_fix(label: dict, text: str) -> tuple[dict, list[str]]:
    """规范 v2.1（2026-10-06，基线评测发现）：家长描述 / 吐槽孩子表现属于痛点，不是对机构不满，不转人工。
    条件：主意图为痛点、没有风险、不是投诉、没有明确要人工、不涉及孩子安全或心理危机。"""
    if (label["h"] and label["i"] == "pain" and not label["r"] and label["q"] != "complaint"
            and not HUMAN_WORDS.search(text) and not WELFARE_WORDS.search(text)):
        return {**label, "h": False}, ["吐槽孩子表现→不转人工"]
    return label, []


QUESTION = re.compile(r"[？?吗呢嘛]|怎么|如何|咋|啥|什么|哪|能不能|可不可以|行不行|是不是|有没有|多少|几|多久|多大|么")
ASKING = re.compile(r"问问|了解|咨询|看看|推荐|建议|请教|想知道")


def question_type_fix(label: dict, text: str) -> tuple[dict, list[str]]:
    """规范 v2.2（2026-10-06，exp01 错例分析发现）：advice 只用于家长在问建议；没有提问的陈述（描述孩子、要求约课）记为 statement。"""
    if label["q"] == "advice" and not QUESTION.search(text) and not ASKING.search(text):
        return {**label, "q": "statement"}, ["无提问的 advice→statement"]
    return label, []
