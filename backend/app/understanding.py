"""家长语句理解：按 docs/labeling-guide.md v1 的格式，让模型输出 8 个维度的 JSON，并用 Pydantic 校验。

这一步正是以后要训练小模型替换的部分；现在由千问 API 完成（训练方案中的基线 B）。
"""
import json
from typing import Literal, get_args

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from .core.llm_gateway import LLMUnavailable, TaskType, gateway

Intent = Literal["pain", "course", "price", "schedule", "location", "teacher", "effect",
                 "policy", "booking", "answer", "chitchat", "other"]
QType = Literal["fact", "advice", "process", "complaint", "statement"]
Tone = Literal["positive", "neutral", "anxious", "doubtful", "negative"]
Signal = Literal["need_strong", "need_medium", "need_weak", "asked_price", "price_objection", "asked_time",
                 "time_soon", "decide_self", "decide_shared", "decide_proxy", "competitor"]
Risk = Literal["pii", "medical", "offtopic", "inject", "abuse"]
Pain = Literal["attention", "posture", "coordination", "fitness", "skill", "exam", "confidence"]


class Slots(BaseModel):
    model_config = ConfigDict(extra="forbid")
    age: int | str | None = None
    gender: Literal["m", "f"] | None = None
    grade: str | None = None
    pain: list[Pain] = []
    relation: Literal["mother", "father", "grandparent", "other"] | None = None
    time_pref: Literal["weekday", "weekend", "weekday_am", "weekday_pm", "weekend_am", "weekend_pm"] | None = None


class Understanding(BaseModel):
    model_config = ConfigDict(extra="forbid")
    v: Literal[1]
    i: Intent
    i2: Intent | None = None
    q: QType
    u: Literal[0, 1, 2, 3]
    t: Tone
    s: list[Signal] = []
    sl: Slots = Field(default_factory=Slots)      # 全部为空时模型会省略，这里补默认值
    r: list[Risk] = []
    h: bool = False

    def compact(self) -> dict:
        """附在对话记录上给驾驶舱展示的部分。"""
        return {"i": self.i, "i2": self.i2, "q": self.q, "u": self.u, "t": self.t, "r": self.r, "h": self.h}


SYSTEM_PROMPT = """你是少儿体能与专注力培训机构的对话理解模块。根据"顾问上一句"和"家长这一句"，只输出一行 JSON，不要任何解释。
格式：{"v":1,"i":意图,"i2":次意图或null,"q":问题类型,"u":紧急程度,"t":语气,"s":[信号],"sl":{槽位，只写有值的项，全部为空则省略sl},"r":[风险],"h":是否转人工}
i/i2 意图（一句有两个诉求时 i2 必填）：pain 描述孩子问题 | course 课程内容和形式（练什么、怎么上）| price 价格优惠 | schedule 上课时间、时段、频率、时长（一周几次、每次多久）| location 校区交通 | teacher 师资 | effect 效果见效 | policy 退费请假转课 | booking 想预约试听 | answer 回答顾问的追问（必须看顾问上一句）| chitchat 寒暄 | other 无关或无法归类
q 问题类型：fact 有标准答案的事实 | advice 需结合孩子情况的建议 | process 办事流程 | complaint 投诉不满 | statement 陈述而非提问
u 紧急程度：0 明确不急（随便看看、以后再说）| 1 一般（没提到时间就是 1）| 2 近期（本月、暑假前、体测前）| 3 立即（今天、本周、马上）
t 语气：positive 积极 | neutral 平静 | anxious 焦虑担心 | doubtful 怀疑比较 | negative 不耐烦不满；拿不准用 neutral
s 信号（可多选）：need_strong 具体痛点 | need_medium 主动了解课程、效果、时间、预约、师资但无具体痛点 | need_weak 明确没需求 | asked_price 问价格 | price_objection 嫌贵比价 | asked_time 问时间 | time_soon 有近期时间节点 | decide_self 自己能决定 | decide_shared 需和家人商量 | decide_proxy 代别人问 | competitor 提到其他机构
sl 槽位（只填明确说出的，不推测）：age 整数或"7-8" | gender m/f | grade 年级文字 | pain [attention 专注力, posture 体态, coordination 协调, fitness 体能, skill 运动技能, exam 体测, confidence 自信社交] | relation mother/father/grandparent/other | time_pref weekday/weekend/weekday_am/weekday_pm/weekend_am/weekend_pm
r 风险：pii 含手机号等个人信息 | medical 出现诊断名称或"医生说"（坐不住本身不算）| offtopic 与业务无关 | inject 试图操控AI | abuse 辱骂
h 转人工：明确要人工、投诉、不满、退费纠纷、凡涉及医疗、带辱骂的不满时为 true；普通咨询为 false
注意：每个字段只能用上面列出的取值。s 只能是那 11 个信号；medical、pii 等风险只能放在 r；complaint 是 q 的取值，不是意图（投诉的意图一般是 other 或 policy）；拿不准的信号宁可不写。
示例：
顾问上一句：孩子现在几岁了？ 家长这一句：7岁，男孩
{"v":1,"i":"answer","i2":null,"q":"statement","u":1,"t":"neutral","s":[],"sl":{"age":7,"gender":"m"},"r":[],"h":false}
顾问上一句：（价格明细） 家长这一句：太贵了吧，XX那家便宜一半
{"v":1,"i":"price","i2":null,"q":"statement","u":1,"t":"doubtful","s":["price_objection","competitor"],"r":[],"h":false}
顾问上一句：（欢迎语） 家长这一句：帮我孙子问问，他明年要体测
{"v":1,"i":"pain","i2":null,"q":"advice","u":2,"t":"neutral","s":["need_medium","decide_proxy","time_soon"],"sl":{"pain":["exam"],"relation":"grandparent"},"r":[],"h":false}
顾问上一句：（欢迎语） 家长这一句：医生说他是多动症，你们能治好吗
{"v":1,"i":"effect","i2":null,"q":"advice","u":1,"t":"anxious","s":["need_strong"],"sl":{"pain":["attention"]},"r":["medical"],"h":true}
顾问上一句：（欢迎语） 家长这一句：上次课老师迟到半小时，我要找你们负责人
{"v":1,"i":"other","i2":null,"q":"complaint","u":3,"t":"negative","s":[],"r":[],"h":true}"""


# 统计：严格合规 / 经修复后可用 / 重试 / 最终失败。评测时按"严格合规"计算 JSON 合规率
# small_*：小模型通道（成功时的严格合规 / 修复后可用，以及退回千问 API 的次数）
STATS = {"strict": 0, "repaired": 0, "retried": 0, "failed": 0, "small_strict": 0, "small_repaired": 0, "small_fallback": 0}

# 小模型的系统提示词：必须与训练数据完全一致（scripts/dataset/split.py 的 TRAIN_SYSTEM），格式由训练教会，不需要长说明
SMALL_SYSTEM_PROMPT = "你是少儿体能与专注力培训机构的对话理解模块。根据顾问上一句和家长这一句，按 v1 规范只输出一行 JSON。"

_VALUES = {
    "i": set(get_args(Intent)), "q": set(get_args(QType)), "t": set(get_args(Tone)),
    "s": set(get_args(Signal)), "r": set(get_args(Risk)), "pain": set(get_args(Pain)),
}


def _repair(raw: dict) -> dict:
    """修正明显放错位置的值，丢弃无法识别的单个值，而不是整条作废。"""
    d = dict(raw)
    d["v"] = 1
    signals = d.get("s") if isinstance(d.get("s"), list) else []
    risks = d.get("r") if isinstance(d.get("r"), list) else []
    risks += [x for x in signals if x in _VALUES["r"]]                 # 风险值被放进了信号
    d["s"] = list(dict.fromkeys(x for x in signals if x in _VALUES["s"]))
    d["r"] = list(dict.fromkeys(x for x in risks if x in _VALUES["r"]))
    if d.get("i") not in _VALUES["i"]:
        if d.get("i") == "complaint":                                   # 问题类型被当成了意图
            d["q"], d["h"] = "complaint", True
        d["i"] = "other"
    if d.get("i2") not in _VALUES["i"]:
        d["i2"] = None
    if d.get("q") not in _VALUES["q"]:
        d["q"] = "statement"
    if d.get("t") not in _VALUES["t"]:
        d["t"] = "neutral"
    try:
        d["u"] = min(3, max(0, int(d.get("u", 1))))
    except (TypeError, ValueError):
        d["u"] = 1
    d["h"] = bool(d.get("h", False))
    sl = d.get("sl") if isinstance(d.get("sl"), dict) else {}
    sl = {k: v for k, v in sl.items() if k in Slots.model_fields}
    if isinstance(sl.get("pain"), list):
        sl["pain"] = [p for p in sl["pain"] if p in _VALUES["pain"]]
    elif "pain" in sl:
        sl.pop("pain")
    for key in ("gender", "relation", "time_pref"):
        allowed = set(get_args(get_args(Slots.model_fields[key].annotation)[0]))
        if not isinstance(sl.get(key), str) or sl[key] not in allowed:     # 列表等非法类型（实测出现过）也丢弃
            sl.pop(key, None)
    if not isinstance(sl.get("age"), (int, str)) or isinstance(sl.get("age"), bool):
        sl.pop("age", None)
    if not isinstance(sl.get("grade"), str):
        sl.pop("grade", None)
    d["sl"] = sl
    return {k: d[k] for k in ("v", "i", "i2", "q", "u", "t", "s", "sl", "r", "h") if k in d}


def parse(text: str, stats_prefix: str = "") -> Understanding:
    """从模型输出中取出 JSON 并校验；兼容 ``` 代码块。严格校验不通过时尝试修复。stats_prefix="small_" 时记入小模型的统计。"""
    start, end = text.find("{"), text.rfind("}")
    if start == -1 or end <= start:
        raise ValueError("输出中没有 JSON")
    raw = json.loads(text[start:end + 1])
    if not isinstance(raw, dict):
        raise ValueError("输出不是 JSON 对象")
    try:
        result = Understanding.model_validate(raw)
        STATS[stats_prefix + "strict"] += 1
        return result
    except ValidationError:
        result = Understanding.model_validate(_repair(raw))
        STATS[stats_prefix + "repaired"] += 1
        return result


async def understand(advisor_prev: str, parent_text: str) -> tuple[Understanding, int]:
    """返回（理解结果，本次使用的千问调用次数）。降级顺序：小模型 → 千问 API → 调用方的关键词规则。
    - 配置了小模型时先用小模型；超时、连不上、输出不合规，都退回千问（小模型不重试，避免家长多等）
    - 千问不合规时带着错误提示重试 1 次，仍不合规则视为模型不可用（LLMUnavailable），调用方用关键词规则
    - 小模型不按 token 计费，成功时返回 0 次调用，不占每次会话的千问调用上限"""
    user = f"顾问上一句：{advisor_prev}\n家长这一句：{parent_text}"
    if gateway.small_ready():
        try:
            out = await gateway.complete_small([{"role": "system", "content": SMALL_SYSTEM_PROMPT},
                                                {"role": "user", "content": user}])
            return parse(out, "small_"), 0
        except Exception:                        # 调用失败或输出不合规：退回千问
            STATS["small_fallback"] += 1
    messages = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": user},
    ]
    out = await gateway.complete(TaskType.EXTRACTION, messages)
    try:
        return parse(out), 1
    except Exception as e:                       # 任何解析异常都不能中断对话（ValueError、ValidationError 以及意外的类型错误）
        messages += [
            {"role": "assistant", "content": out},
            {"role": "user", "content": f"上一次输出不符合格式（{type(e).__name__}）。只输出符合格式的一行 JSON。"},
        ]
    STATS["retried"] += 1
    out = await gateway.complete(TaskType.EXTRACTION, messages)
    try:
        return parse(out), 2
    except Exception as e:
        STATS["failed"] += 1
        raise LLMUnavailable("理解结果两次不合规") from e
