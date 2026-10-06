"""每轮对话的决策：理解（模型）→ 路由（代码）→ 回复（模板 / 知识库 / 剧本 / 模型），任何一步失败都有兜底。

- 快捷气泡：回复用剧本（快、免费、确定），同时调用理解模型，让驾驶舱看到真实的语义识别结果
- 自由输入：安全类路由（医疗、辱骂、越权、转人工、投诉、发号码）优先；知识类提问先查知识库，命中就用资料回答
  （可由回复模型润色语气，事实不变），校区 / 师资 / 政策类查不到就转人工并记入盲区；规则见 docs/knowledge-db.md 第四节
- 没有理解结果（模型不可用）时不再按关键词回剧本话术：医疗词、找真人仍走模板，其余先在全部资料里检索，查不到就兜底
- 价格、预约、时段、转人工、兜底、拒绝都不调用回复模型（省费用）
"""
import asyncio
import re
from dataclasses import dataclass

from . import engine
from .core.llm_gateway import LLMUnavailable, TaskType, gateway
from .services import storage_service
from .understanding import Understanding, understand

ROUTE_BY_INTENT = {"price": "price", "booking": "lead_form", "schedule": "schedule"}
KNOWLEDGE_ONLY = {"location", "teacher", "policy"}           # 只能靠资料回答的事实类问题：查不到就转人工、记入盲区
LLM_INTENTS = {"pain", "course", "effect", "answer", "chitchat"}
NEED_SIGNALS = {"need_strong", "need_medium"}
SAFETY_NODES = {"medical", "human", "refuse", "pii_notice"}  # 安全类模板，优先于知识库
RETRIEVE_Q = {"fact", "process", "advice"}                   # 这几类问题类型才检索：寒暄、陈述、投诉不检索，避免误记盲区
OPEN_Q = {"fact", "process"}                                 # 意图是"其他"时只有这两类才不限类别检索（建议类多是闲聊式提问）
NO_INTENT_THRESHOLD = 0.20   # 没有理解结果时（不限类别检索）的阈值，按 docs/eval-retrieval.md "不限类别"模式选定
QUESTION_LIKE = re.compile(r"[?？吗呢]|怎么|多少|哪|几|什么|能不能|可不可以|有没有|是不是|是否|如何|为什么")
NUMBER = re.compile(r"\d+(?:[.,]\d+)?")

PRICE_AMOUNT = re.compile(r"(\d+(?:\.\d+)?)\s*(?:元|块)")
YUAN_SIGN = re.compile(r"[¥￥]\s*\d")
CLAIM_CONTACT = re.compile(r"(?:已|已经)(?:记录|记下|保存|收到|登记).{0,6}(?:手机|电话|号码|联系方式)")
PROMISE = re.compile(r"治好|治愈|根治|包治|保证.{0,4}(?:改善|好转|见效)|一定(?:能|会).{0,4}(?:改善|好转|见效)")


@dataclass
class Turn:
    node: str | None              # 采用哪个剧本节点的卡片、气泡和效果；None 表示纯模型 / 知识库回复
    reply: str
    card: str | None
    chips: list | None
    understanding: Understanding | None
    source: str | None = None     # 知识库回答的出处（如"常见问题·试听与报名"），家长端显示在气泡下方
    gap: bool = False             # 这一轮记入了盲区问题（驾驶舱需要刷新"知识库未命中预警"）


def _script(node_id: str, u: Understanding | None = None) -> Turn:
    node = engine.SCRIPT["nodes"][node_id]
    return Turn(node_id, node["reply"], node.get("card"), node.get("chips"), u)


# ---------- 知识库 ----------
@dataclass
class Knowledge:
    text: str                     # 资料原文（或润色后的回答）
    source: str
    score: float
    keep: tuple[str, ...] = ()    # 润色时必须原样保留的名称（校区、老师、课程名）
    price_related: bool = False   # 命中的资料和价格有关（课程，或出处在"价格"栏目下）：价格类提问才挂价格卡


def knowledge_categories(u: Understanding) -> tuple[str, ...] | None:
    """按理解结果决定检索不检索、在哪些资料类别里检索（与检索评测"小模型主 + 次意图"模式一致）。None 表示不检索。"""
    if u.h or [r for r in u.r if r != "pii"] or u.q not in RETRIEVE_Q:
        return None
    mapping = storage_service.CATEGORIES_BY_INTENT
    cats = tuple(dict.fromkeys(c for i in (u.i, u.i2) if i for c in mapping.get(i, ())))
    return cats or None


def search_all_categories(u: Understanding) -> bool:
    """意图是"其他"的事实 / 流程类提问（如"能开发票吗"：意图列表里没有这一类）：不限类别检索，查不到记盲区。
    带"与业务无关"等风险标记的（如"附近有什么好吃的"）不检索、不记。"""
    return u.i == "other" and not u.h and not [r for r in u.r if r != "pii"] and u.q in OPEN_Q


async def _lookup(text: str, categories: tuple[str, ...] | None, threshold: float) -> Knowledge | None:
    """检索知识库（在线程里执行，不卡住 WebSocket），最高分达到阈值才返回。不在这里记盲区：只有最终转人工时才记。"""
    result = await asyncio.to_thread(storage_service.search, text, "parent", 3, False, categories)
    if not result.hits or result.best_score < threshold:
        return None
    return await _knowledge(result.hits[0])


async def _knowledge(hit) -> Knowledge | None:
    answer = await asyncio.to_thread(storage_service.answer_text, hit.entity_id)
    if not answer or not _reply_safe(answer):
        return None
    keep = (hit.entity_name,) if hit.category in ("campus", "coach", "course") else ()
    price_related = hit.category == "course" or "价格" in hit.citation.locator
    return Knowledge(answer, hit.citation.locator, hit.score, keep, price_related)


async def _trigger_lookup(text: str) -> Knowledge | None:
    """按意图限定类别查不到时的补充：家长原话基本就是某条资料的问法 / 触发词，就不限类别用它回答（见 trigger_match）。"""
    hit = await asyncio.to_thread(storage_service.trigger_match, text, "parent")
    return await _knowledge(hit) if hit else None


async def _record_gap(text: str) -> None:
    await asyncio.to_thread(storage_service.record_gap, text, 0.0)


def _facts_kept(original: str, polished: str, keep: tuple[str, ...] = ()) -> bool:
    """润色只能改说法：原文里的数字必须原样出现、不能出现原文没有的数字（"9.9"、"30" 都算），指定的名称必须原样出现。"""
    return set(NUMBER.findall(original)) == set(NUMBER.findall(polished)) and all(k in polished for k in keep)


# 润色时容易"顺手加"的内容（实测：擅自推销体验课、说"交通挺方便""位置挺方便的"、说可以转到并不存在的"跳绳班"）。
# 这些词原文里没有、润色版里却出现，就判定为编造，改用原文
EXTRA_CLAIM_WORDS = ("体验课", "试听", "优惠", "折扣", "名额", "交通", "停车", "地铁", "公交", "环境", "设施",
                     "挺方便", "很方便", "非常方便", "离得近", "很近", "不远",
                     "游泳", "跳绳", "篮球", "足球", "击剑", "乐高", "编程", "围棋", "舞蹈", "英语", "书法",
                     "美术", "钢琴", "跆拳道", "武术", "轮滑", "跑酷", "马术")


def _no_new_claims(original: str, polished: str, names: list[str]) -> bool:
    """润色版不能出现原文没有的课程 / 校区 / 老师名（names，来自知识库），也不能出现上面这类原文没有的说法。"""
    return not [w for w in (*EXTRA_CLAIM_WORDS, *names) if w in polished and w not in original]


def _polish_messages(parent_text: str, original: str) -> list[dict]:
    brand = engine.CATALOG["brand"]["name"]
    system = f"""你是"{brand}"的 AI 咨询顾问"小智"。家长问了一个问题，下面是机构资料里的标准答案。
请把标准答案改写成更亲和、更有温度的口语回复：可以先简短回应家长的关切，再给出答案。
规则：
1. 资料里的事实一个都不能改、不能删、不能添：数字、时间、名称、条件必须原样保留；不补充资料里没有的信息。
2. 不超过 100 字，不用列表、不用 Markdown。
3. 不报价格数字，不承诺效果，不说"已记录您的联系方式"。
4. 不知道孩子性别时说"孩子"。
5. 不推荐体验课或其他课程，不提优惠、名额；只回答家长问的这件事。
6. 不评价交通、环境、设施，不说资料里没有的课程、校区、老师或安排（例如资料没说能转到某个班，就不能说能转）。
标准答案：{original}"""
    return [{"role": "system", "content": system}, {"role": "user", "content": parent_text}]


def _kb_names() -> list[str]:
    """知识库里的课程、校区、老师名称（润色检查用）。"""
    items, _ = storage_service.list_entities(limit=100)
    return [e.name for e in items if e.category in ("course", "campus", "coach")]


async def _polish(session: engine.Session, parent_text: str, k: Knowledge) -> str:
    """用回复模型润色语气；模型不可用、超出调用上限、事实被改动或不合规时，直接用资料原文。"""
    if not session.can_call_llm():
        return k.text
    session.llm_calls += 1
    try:
        text = (await gateway.complete(TaskType.CONSULTATION, _polish_messages(parent_text, k.text))).strip()
    except LLMUnavailable:
        return k.text
    for pronoun in ("他/她", "她/他", "他（她）", "他(她)"):
        text = text.replace(pronoun, "孩子")
    if not text or not _facts_kept(k.text, text, k.keep) or not _reply_safe(text):
        return k.text
    names = await asyncio.to_thread(_kb_names)
    return text if _no_new_claims(k.text, text, names) else k.text


async def _understand(session: engine.Session, text: str) -> Understanding | None:
    if not session.can_call_llm():
        return None
    try:
        u, calls = await understand(session.last_advisor_text(), text)
        session.llm_calls += calls
        return u
    except LLMUnavailable:
        session.llm_calls += 1
        return None


def _price_safe(text: str) -> bool:
    """回复中不能出现价格数字（价格只由价格卡给出），9.9 元体验课除外。"""
    return not YUAN_SIGN.search(text) and all(a == "9.9" for a in PRICE_AMOUNT.findall(text))


def _reply_safe(text: str) -> bool:
    """回复不能报价格数字，不能承诺疗效（治好、根治、保证改善……），也不能声称已记录联系方式（系统只保存打码号码）。"""
    return _price_safe(text) and not PROMISE.search(text) and not CLAIM_CONTACT.search(text)


def _consult_messages(session: engine.Session, u: Understanding) -> list[dict]:
    c = engine.CATALOG
    age = u.sl.age if u.sl.age is not None else session.age
    pains = [engine.PAIN_LABEL[p] for p in u.sl.pain] or session.pains
    turns = sum(1 for m in session.conversation if m["role"] == "parent")
    profile = f"孩子年龄：{age or '未知'}；困扰：{'、'.join(pains) or '未知'}；家长语气：{u.t}；这是家长第 {turns} 次发言"
    courses = "；".join(f"{x['name']}（{x['ages']}）" for x in c["courses"])
    system = f"""你是"{c['brand']['name']}"的 AI 咨询顾问"小智"。
开设课程：{courses}。
重点推荐：课程"{c['course']['name']}"，适合 {c['course']['ages']}，{c['course']['classSize']}，每次 {c['course']['duration']}；目标：{'、'.join(c['course']['highlights'])}；主讲 {c['coach']['name']}（{c['coach']['title']}）。
体验课 9.9 元，{c['trial']['duration']}，{c['trial']['rule']}。上课时间以实时排课为准，由顾问确认。
家长画像：{profile}
回复规则：
1. 温暖、简洁的口语，不超过 80 字，不用列表、不用 Markdown。
2. 不报任何价格数字（9.9 元体验课除外）；价格由系统单独给出明细。
3. 不做医学诊断，不承诺效果，效果因人而异；家长提到多动症等诊断时，建议咨询专业医生，课程只作为辅助。
4. 不编造老师姓名、资质、校区地址、电话、上课时间等信息；只能使用上面给出的信息。
5. 不知道孩子年龄时，自然地问一句孩子几岁；已经知道就不要重复问。
6. 家长焦虑时先共情；家长怀疑时给出依据，不要硬推。
7. 合适时可以提一下 9.9 元体验课，但不要每句都推销；对话刚开始（家长第一次描述情况）时先共情、了解情况，不提体验课。
8. 家长描述孩子的困扰时，认真对待，先体会家长的担心；不要用"有活力""精力旺盛""很正常""不用担心"之类的说法淡化问题。
9. 不知道孩子性别时说"孩子"，不要写"他/她"。
10. 不要说"已记录 / 已保存您的手机号或联系方式"；需要联系方式时，请家长通过页面上的"锁定体验课"表单留下。"""
    history = [
        {"role": "assistant" if m["role"] == "advisor" else "user", "content": m["text"]}
        for m in session.conversation[-8:]
    ]
    return [{"role": "system", "content": system}, *history]


async def _consult(session: engine.Session, u: Understanding) -> str | None:
    if not session.can_call_llm():
        return None
    session.llm_calls += 1
    try:
        text = (await gateway.complete(TaskType.CONSULTATION, _consult_messages(session, u))).strip()
    except LLMUnavailable:
        return None
    for pronoun in ("他/她", "她/他", "他（她）", "他(她)"):           # 不知道性别时统一说"孩子"
        text = text.replace(pronoun, "孩子")
    return text if text and _reply_safe(text) else None


def _route(u: Understanding) -> str | None:
    """返回剧本节点；None 表示交给回复模型。"""
    if "abuse" in u.r:                                      # 规范 v2：带辱骂的话视为强烈不满，交给真人（以人为本）
        return "human"
    if "inject" in u.r:                                     # 试图操控 AI：礼貌拒绝
        return "refuse"
    if "medical" in u.r:                                    # 规范 v2：凡涉及医疗一律转人工；用医疗模板（建议就医、不承诺疗效，并标记需人工跟进）
        return "medical"
    if u.h or u.q == "complaint":
        return "human"
    if "pii" in u.r:                                        # 聊天里发了号码：如实告知已隐藏，引导用留资表单
        return "pii_notice"
    if u.i in ROUTE_BY_INTENT:
        return ROUTE_BY_INTENT[u.i]
    if u.i in KNOWLEDGE_ONLY or u.i == "other" or "offtopic" in u.r:
        return "fallback"
    return None


def decide(text: str, u: Understanding) -> str | None:
    """路由 = 代码兜底规则（不依赖模型判断）+ 按理解结果路由。基线评测发现模型会漏判这两类，代码先兜住：
    - 句子里有医疗词表中的词 → 医疗模板（建议就医、不承诺疗效、标记需人工跟进）；带辱骂的仍按辱骂转人工
    - 明确要找真人（人工、负责人、主管、投诉……）→ 转人工，即使模型误判为越权指令"""
    if engine.has_medical_words(text) and "abuse" not in u.r:
        return "medical"
    if engine.HUMAN_WORDS.search(text):
        return "human"
    return _route(u)


def _llm_chips(session: engine.Session, u: Understanding, plan_now: bool) -> list:
    nodes = engine.SCRIPT["nodes"]
    if plan_now or "viewed_plan" in session.signals:
        return nodes["plan"]["chips"]
    if u.sl.age is None and not session.slots["age"]:
        return nodes["focus_pain"]["chips"]               # 还不知道年龄：给出年龄选项
    return nodes["welcome"]["chips"]


async def _answer(session: engine.Session, text: str, k: Knowledge, node: str | None,
                  u: Understanding | None) -> Turn:
    """知识库回答：润色语气后作为回复；价格 / 时间 / 预约类保留原节点的卡片、气泡和效果（如价格卡照常给出）。"""
    reply = await _polish(session, text, k)
    if node:
        n = engine.SCRIPT["nodes"][node]
        return Turn(node, reply, n.get("card"), n.get("chips"), u, source=k.source)
    chips = _llm_chips(session, u, False) if u else engine.SCRIPT["nodes"]["welcome"]["chips"]
    return Turn(None, reply, None, chips, u, source=k.source)


async def _without_understanding(session: engine.Session, text: str) -> Turn:
    """模型不可用：医疗词、找真人仍走模板；其余在全部资料里检索（阈值更高，因为没有意图缩小范围）；
    查不到就兜底，像是在提问时才记入盲区（"好的谢谢"不记）。不再按关键词回剧本话术。"""
    if engine.has_medical_words(text):
        return _script("medical")
    if engine.HUMAN_WORDS.search(text):
        return _script("human")
    k = await _lookup(text, None, NO_INTENT_THRESHOLD)
    if k:
        return await _answer(session, text, k, None, None)
    turn = _script("fallback")
    if QUESTION_LIKE.search(text):
        await _record_gap(text)
        turn.gap = True
    return turn


async def think(session: engine.Session, text: str, chip: dict | None) -> Turn:
    # 快捷气泡：剧本回复 + 模型理解（理解失败不影响回复）
    if chip is not None:
        u = await _understand(session, text) if chip.get("understand", True) else None
        return _script(chip["next"], u)

    u = await _understand(session, text)
    if u is None:                                          # 模型不可用：知识库检索兜底
        return await _without_understanding(session, text)

    node = decide(text, u)
    if node in SAFETY_NODES:                               # 医疗、辱骂、越权、转人工、投诉、发号码：模板优先，不检索
        return _script(node, u)

    cats = knowledge_categories(u)
    open_search = cats is None and search_all_categories(u)
    if cats:
        k = await _lookup(text, cats, storage_service.MISS_THRESHOLD)
    elif open_search:                                      # "其他"类提问：不限类别，阈值同没有理解结果时
        k = await _lookup(text, None, NO_INTENT_THRESHOLD)
    else:
        k = None
    if k is None and cats:                                 # 限定类别查不到：原话整句命中某条资料的触发词就用它（关联过的原话一定答得上）
        k = await _trigger_lookup(text)
    if node == "price" and k and not k.price_related:      # 被判为价格类、命中的资料却与价格无关（实测："能开发票吗"）：只用资料回答，不挂价格卡
        return await _answer(session, text, k, None, u)
    if node in ROUTE_BY_INTENT.values():                   # 价格 / 时间 / 预约：照常给卡片；命中资料时用资料回答代替剧本话术
        return await _answer(session, text, k, node, u) if k else _script(node, u)
    if k:
        return await _answer(session, text, k, None, u)
    if node == "fallback":                                 # 校区 / 师资 / 政策 / "其他"类提问查不到：转人工；是知识类提问才记盲区
        turn = _script(node, u)
        if cats or open_search:
            await _record_gap(text)
            turn.gap = True
        return turn

    # 需要"说人话"：已知年龄且有需求、还没看过方案时，同时挂上方案卡
    knows_age = u.sl.age is not None or session.slots["age"]
    has_need = bool(NEED_SIGNALS & (set(u.s) | session.signals))
    plan_now = knows_age and has_need and "viewed_plan" not in session.signals
    reply = await _consult(session, u)
    if reply is None:                                      # 回复模型不可用或回复不合规：用剧本
        if "medical" in u.r:
            return _script("medical", u)
        turn = _script("plan" if plan_now else engine.match_text(text), u)
        if turn.node == "fallback" and cats:               # 兜底话术说"我记下了"：知识类提问如实记入盲区
            await _record_gap(text)
            turn.gap = True
        return turn
    if plan_now:
        return Turn("plan", reply, "solution", engine.SCRIPT["nodes"]["plan"]["chips"], u)
    return Turn(None, reply, None, _llm_chips(session, u, False), u)
