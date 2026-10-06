"""剧本与会话状态：按 data/demo/chat-script.json 提供剧本回复（模型不可用时的兜底），并维护一个房间的实时线索。

只做纯数据处理，不涉及网络和等待；调用模型的决策在 brain.py，时序在 realtime.py。
"""
import json
import re
import time
from pathlib import Path

from .scoring import bant_of, grade_of, score_of
from .services import catalog, storage_service

DATA_DIR = Path(__file__).resolve().parents[2] / "data" / "demo"
SCRIPT = json.loads((DATA_DIR / "chat-script.json").read_text(encoding="utf-8"))
storage_service.init_db()                       # SQLite 是唯一数据源；空库时导入澄星知识库（data/demo/knowledge-base.json）
CATALOG = catalog.build_catalog()               # 品牌、方案卡、价格、时间偏好（与 GET /api/catalog 相同）


def refresh_catalog() -> None:
    """管理后台改了资料后调用：回复模型提示词、时间偏好校验立即用上新内容。"""
    global CATALOG
    CATALOG = catalog.build_catalog()

# 气泡文字 → 气泡定义。同名气泡在各节点含义一致，所以按文字全局查找即可
CHIPS: dict[str, dict] = {}
for _node in SCRIPT["nodes"].values():
    for _chip in _node.get("chips", []):
        CHIPS.setdefault(_chip["label"], _chip)

MASKED_PHONE = re.compile(r"^1\d{2}\*{4}\d{4}$")
# 家长明确要找真人（规范：明确要人工一律转人工）。与 scripts/dataset/rules_v2.py 的 HUMAN_WORDS 保持一致
HUMAN_WORDS = re.compile(r"人工|真人|负责人|主管|谁管|有没有人管|不跟AI|投诉", re.I)
SLOT_KEYS = ("age", "pain", "budget", "authority", "timeline")
SESSION_LLM_CAP = 30          # 每次会话最多调用模型的次数，超过后改用剧本（费用控制）

# 模型理解结果 → 驾驶舱展示用的中文
PAIN_LABEL = {"attention": "专注力不足", "posture": "体态问题", "coordination": "协调性差", "fitness": "体能较弱",
              "skill": "运动技能提升", "exam": "体测备考", "confidence": "自信与社交"}
TOPIC_BY_PAIN = {"attention": "专注力", "posture": "体态", "coordination": "感统协调", "fitness": "体能",
                 "skill": "运动技能", "exam": "体测", "confidence": "自信社交"}
FOCUS_BY_INTENT = {"price": "价格", "schedule": "上课时间", "location": "校区", "teacher": "师资", "effect": "效果",
                   "policy": "退费政策", "course": "课程内容", "booking": "体验课"}
TAG_BY_SIGNAL = {"price_objection": "觉得偏贵", "competitor": "提到其他机构", "decide_shared": "需家人商量",
                 "decide_proxy": "代他人咨询", "time_soon": "近期有需求", "need_weak": "随便看看", "asked_price": "问过价格"}
RELATION_NOTE = {"mother": "妈妈本人咨询", "father": "爸爸本人咨询", "grandparent": "祖辈代为咨询", "other": "亲友代为咨询"}


def find_chip(label: str) -> dict | None:
    return CHIPS.get(label)


def has_medical_words(text: str) -> bool:
    return any(word in text for word in SCRIPT["medicalWords"])


def match_text(text: str) -> str:
    """自由输入按关键词匹配节点；涉及医疗诊断的一律走医疗模板（不暗示疗效），明确要人工的转人工；匹配不到返回兜底节点。"""
    if has_medical_words(text):
        return "medical"
    if HUMAN_WORDS.search(text):
        return "human"
    for rule in SCRIPT["keywords"]:
        if any(word in text for word in rule["words"]):
            return rule["next"]
    return "fallback"


def valid_lead(phone_masked: str, slot: str) -> bool:
    """留资：只接受打码后的号码；slot 是时间偏好（具体时段由顾问按实时排课确认）。"""
    return bool(MASKED_PHONE.match(phone_masked or "")) and slot in CATALOG["timePreferences"]


def _now() -> str:
    return time.strftime("%H:%M")


class Session:
    """一个房间的一次会话：对话记录、信号、实时线索。"""

    def __init__(self, room: str, stats: dict[str, int] | None = None):
        self.room = room
        self.lead_id = f"LIVE-{room}"
        self.sid = f"{room}-{int(time.time() * 1000)}"    # 会话编号：写入会话记录表（同一房间重置场景后是新会话）
        self.signals: set[str] = set()
        self.stats = stats if stats is not None else {}   # 对看板的累计增量（由房间持有，重置场景后继续累计）
        self.conversation: list[dict] = []
        self.typing: str | bool = False
        self.age: str | None = None
        self.topic: str | None = None
        self.stage = "初步咨询"
        self.summary = "刚刚接入，正在与 AI 顾问对话。"
        self.pains: list[str] = []
        self.focus: list[str] = []
        self.tags: list[str] = []
        self.slots = {k: False for k in SLOT_KEYS}
        self.phone_left = False
        self.playbook_key: str | None = None
        self.started = False                     # 家长是否已经说过话（之后才出现在线索队列）
        self.gender: str | None = None
        self.grade: str | None = None
        self.note = "实时会话 · 来自展位 iPad"
        self.llm_calls = 0                       # 本次会话已调用模型的次数
        self.engine = "script"                   # 最近一轮由谁理解：llm（模型）/ script（剧本兜底）

    # ---------- 对话 ----------
    def parent_says(self, text: str) -> None:
        if not self.started:
            self.started = True
            self._count("visits", "dialogs")
        self.conversation.append({"role": "parent", "time": _now(), "text": text})

    def advisor_says(self, node_id: str) -> dict:
        node = SCRIPT["nodes"][node_id]
        self.conversation.append({"role": "advisor", "time": _now(), "text": node["reply"]})
        return {"text": node["reply"], "card": node.get("card"), "chips": node.get("chips")}

    def advisor_reply(self, text: str, card: str | None, chips: list | None, source: str | None = None) -> dict:
        """source：知识库回答的出处，家长端显示在气泡下方；驾驶舱对话流里同样带上。"""
        entry = {"role": "advisor", "time": _now(), "text": text}
        if source:
            entry["source"] = source
        self.conversation.append(entry)
        return {"text": text, "card": card, "chips": chips, "source": source}

    def last_advisor_text(self) -> str:
        return next((m["text"] for m in reversed(self.conversation) if m["role"] == "advisor"), "（欢迎语）")

    def can_call_llm(self) -> bool:
        return self.llm_calls < SESSION_LLM_CAP

    def welcome(self) -> dict:
        node = SCRIPT["nodes"][SCRIPT["start"]]
        self.conversation.append({"role": "advisor", "time": _now(), "text": node["reply"]})   # 驾驶舱对话流从欢迎语开始
        return {"text": node["reply"], "card": None, "chips": node["chips"]}

    # ---------- 分析：把节点和气泡带来的影响写入线索 ----------
    def apply(self, node_id: str, chip_set: dict | None = None) -> None:
        if chip_set and chip_set.get("age"):
            self.age = chip_set["age"]
            self.slots["age"] = True
            self.signals.add("profiled")
        fx = SCRIPT["nodes"][node_id].get("effects", {})
        self.signals.update(fx.get("signals", []))
        self.topic = fx.get("topic", self.topic)
        self.stage = fx.get("stage", self.stage)
        self.summary = fx.get("summary", self.summary)
        self.playbook_key = fx.get("playbook", self.playbook_key)
        self.phone_left = self.phone_left or fx.get("phoneLeft", False)
        for key in fx.get("slots", []):
            self.slots[key] = True
        for field in ("pains", "focus", "tags"):
            bucket = getattr(self, field)
            bucket.extend(v for v in fx.get(field, []) if v not in bucket)
        for stat in fx.get("stats", []):
            if f"counted:{stat}" not in self.signals:       # 同一会话内每项只计一次
                self.signals.add(f"counted:{stat}")
                self._count(stat)

    def absorb(self, u) -> None:
        """吸收模型对家长这一句的理解（Understanding）：信号、槽位、画像、标签；并把理解结果附在这条家长消息上。"""
        self.engine = "llm"
        for m in reversed(self.conversation):
            if m["role"] == "parent":
                m["u"] = u.compact()
                break
        self.signals.update(u.s)
        sl = u.sl
        if sl.age is not None:
            self.age = f"{sl.age} 岁" if isinstance(sl.age, int) else f"{str(sl.age).replace('-', '～')} 岁"
            self.slots["age"] = True
            self.signals.add("profiled")
        self.gender = {"m": "男", "f": "女"}.get(sl.gender or "", self.gender)
        self.grade = sl.grade or self.grade
        for p in sl.pain:
            if PAIN_LABEL[p] not in self.pains:
                self.pains.append(PAIN_LABEL[p])
            self.topic = self.topic or TOPIC_BY_PAIN[p]
        if sl.relation:
            self.note = RELATION_NOTE[sl.relation]
        if sl.pain or "need_strong" in u.s:
            self.slots["pain"] = True
        if {"asked_price", "price_objection"} & set(u.s):
            self.slots["budget"] = True
        if {"decide_self", "decide_shared", "decide_proxy"} & set(u.s) or sl.relation:
            self.slots["authority"] = True
        if {"asked_time", "time_soon"} & set(u.s) or u.u in (0, 2, 3):
            self.slots["timeline"] = True
        for intent in (u.i, u.i2):
            label = FOCUS_BY_INTENT.get(intent or "")
            if label and label not in self.focus:
                self.focus.append(label)
        if u.i == "course":
            self.topic = self.topic or "体能课"
        new_tags = [PAIN_LABEL[p] for p in sl.pain] + [TAG_BY_SIGNAL[x] for x in u.s if x in TAG_BY_SIGNAL]
        if u.u == 3:
            new_tags.append("希望尽快开始")
        if "medical" in u.r:
            new_tags.append("涉及医疗诊断")
        if u.h:
            new_tags.append("需人工跟进")
        self.tags.extend(t for t in new_tags if t not in self.tags)

    def _count(self, *keys: str) -> None:
        for k in keys:
            self.stats[k] = self.stats.get(k, 0) + 1

    # ---------- 推送给驾驶舱的数据 ----------
    def lead(self) -> dict:
        bant = bant_of(self.signals)
        score = score_of(bant)
        title = f"{self.age or '新访客'} · {self.topic or '咨询中'}"
        return {
            "id": self.lead_id,
            "status": "live",
            "title": title,
            "child": {"age": self.age, "gender": self.gender, "grade": self.grade},
            "channel": "展位 iPad",
            "stage": self.stage,
            "tags": self.tags,
            "summary": self.summary,
            "lastActive": "刚刚",
            "phoneLeft": self.phone_left,
            "bant": bant,
            "score": score,
            "grade": grade_of(score),
            "engine": self.engine,
        }

    def detail(self) -> dict:
        return {
            "profile": {"pains": self.pains, "focus": self.focus, "note": self.note},
            "slots": self.slots,
            "playbook": SCRIPT["playbooks"].get(self.playbook_key) if self.playbook_key else None,
            "conversation": self.conversation,
            "typing": self.typing,
        }
