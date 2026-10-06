"""大模型网关、理解、路由与回复（使用假的模型客户端，不联网）。"""
import asyncio
import json
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from app import brain, engine, realtime
from app.core.llm_gateway import LLMUnavailable, TaskType, gateway
from app.core.privacy import mask_pii
from app.main import app
from app.understanding import understand

from test_realtime import recv_lead, recv_until


class FakeCompletions:
    """按顺序返回预设的输出；元素是异常时抛出该异常。记录每次调用的参数。"""

    def __init__(self, outputs):
        self.outputs = list(outputs)
        self.calls = []

    async def create(self, **kwargs):
        self.calls.append(kwargs)
        out = self.outputs.pop(0)
        if isinstance(out, Exception):
            raise out
        return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=out))],
                               usage=SimpleNamespace(prompt_tokens=100, completion_tokens=20))


@pytest.fixture
def fake_llm(monkeypatch):
    def install(*outputs):
        completions = FakeCompletions(outputs)
        monkeypatch.setattr(gateway, "client", SimpleNamespace(chat=SimpleNamespace(completions=completions)))
        monkeypatch.setattr(gateway, "daily_budget", 10_000_000)
        return completions
    return install


def u(**kw):
    base = {"v": 1, "i": "other", "i2": None, "q": "statement", "u": 1, "t": "neutral", "s": [], "r": [], "h": False}
    return json.dumps({**base, **kw}, ensure_ascii=False)


@pytest.fixture(autouse=True)
def fast(monkeypatch):
    monkeypatch.setattr(realtime, "TYPING_DELAY", 0)
    monkeypatch.setattr(realtime, "ANALYSIS_DELAY", 0)
    monkeypatch.setattr(realtime, "PER_SECOND", 100)
    realtime.rooms.clear()
    realtime.ip_connections.clear()


# ---------- 脱敏 ----------
def test_mask_pii():
    assert mask_pii("我手机 138 0000 1234，打给我") == ("我手机 138****1234，打给我", True)   # 测试一律用明显的假号码
    assert mask_pii("13800001234")[0] == "138****1234"
    assert mask_pii("身份证 110101201501011234")[0] == "身份证 [身份证号]"
    assert mask_pii("已提交：138****0000 · 周六 10:00") == ("已提交：138****0000 · 周六 10:00", False)
    assert mask_pii("孩子 7 岁，上课坐不住") == ("孩子 7 岁，上课坐不住", False)


# ---------- 网关 ----------
def test_gateway_unavailable_without_key():
    assert gateway.status()["enabled"] is False
    with pytest.raises(LLMUnavailable):
        asyncio.run(gateway.complete(TaskType.EXTRACTION, []))


def test_circuit_breaker_opens_after_three_failures(fake_llm):
    fake = fake_llm(*(TimeoutError() for _ in range(5)))
    for _ in range(4):
        with pytest.raises(LLMUnavailable):
            asyncio.run(gateway.complete(TaskType.EXTRACTION, []))
    assert len(fake.calls) == 3                                    # 第 4 次直接熔断，没有真的调用
    assert gateway.status()["reason"] == "熔断中"


def test_daily_budget(fake_llm, monkeypatch):
    fake_llm("x", "y")
    monkeypatch.setattr(gateway, "daily_budget", 100)
    asyncio.run(gateway.complete(TaskType.EXTRACTION, []))         # 用掉 120 token
    with pytest.raises(LLMUnavailable, match="预算"):
        asyncio.run(gateway.complete(TaskType.EXTRACTION, []))


def test_status_has_no_secret(fake_llm):
    fake_llm()
    text = json.dumps(TestClient(app).get("/api/llm/status").json(), ensure_ascii=False)
    assert "enabled" in text and "sk-" not in text and "api_key" not in text.lower()


# ---------- 理解 ----------
def test_understand_parses_fenced_json(fake_llm):
    fake = fake_llm("```json\n" + u(i="price", q="fact", s=["asked_price"]) + "\n```")
    result, calls = asyncio.run(understand("（欢迎语）", "多少钱"))
    assert result.i == "price" and calls == 1
    assert fake.calls[0]["temperature"] == 0.0


def test_understand_retries_once_then_gives_up(fake_llm):
    fake_llm("不是 JSON", u(i="pain"))
    assert asyncio.run(understand("x", "y"))[1] == 2
    fake_llm("完全不是 JSON", "[1, 2, 3]")                         # 能修复的会被修复，这里两次都无法解析
    with pytest.raises(LLMUnavailable):
        asyncio.run(understand("x", "y"))


# ---------- 路由与回复 ----------
def test_price_guard():
    assert brain._price_safe("体验课只要 9.9 元，先试试～")
    assert not brain._price_safe("正课每节 150 元")
    assert not brain._price_safe("¥3300 的课时包")


def test_route_table():
    def r(**kw):
        return brain._route(brain.Understanding.model_validate_json(u(**kw)))
    assert r(i="price") == "price" and r(i="booking") == "lead_form" and r(i="schedule") == "schedule"
    assert r(i="pain", h=True) == "human" and r(i="other", q="complaint") == "human"
    assert r(i="location") == "fallback" and r(i="pain", r=["inject"]) == "refuse"
    assert r(i="pain") is None and r(i="effect") is None
    assert r(i="booking", r=["pii"]) == "pii_notice" and r(i="pain", r=["pii"], h=True) == "human"
    assert r(i="other", r=["abuse"]) == "human" and r(i="other", r=["abuse", "inject"]) == "human"   # 辱骂转人工（v2）
    assert r(i="effect", r=["medical"]) == "medical" and r(i="pain", r=["medical"], h=True) == "medical"   # 医疗一律转人工（v2）


def test_code_guards_override_model():
    """基线评测发现：模型把"找负责人"误判为越权、把诊断词漏判为普通痛点。代码兜底先处理。"""
    def d(text, **kw):
        return brain.decide(text, brain.Understanding.model_validate_json(u(**kw)))
    assert d("找负责人", i="other", r=["inject"]) == "human"
    assert d("这系统卡得没法聊叫主管来", i="other", r=["inject"]) == "human"
    assert d("孩子确诊了多动症，课程有用吗", i="effect") == "medical"
    assert d("医生说他有点抽动，还能上课吗", i="course", r=["abuse"]) == "human"   # 辱骂优先转人工
    assert d("你们有什么课", i="course") is None                                       # 普通咨询不受影响
    assert engine.match_text("我要投诉") == "human" and engine.match_text("一节课多少钱") == "price"


def test_session_llm_cap(fake_llm, monkeypatch):
    fake = fake_llm()
    monkeypatch.setattr(engine, "SESSION_LLM_CAP", 0)
    s = engine.Session("TEST")
    turn = asyncio.run(brain.think(s, "星河校区在哪", None))
    assert turn.understanding is None and not fake.calls             # 超过上限：不调用模型（理解和润色都不调用）
    assert "星桥路 126 号" in turn.reply and turn.source              # 知识库原文回答，带出处


# ---------- 端到端（WebSocket） ----------
def test_free_text_goes_through_model(fake_llm, client):
    fake = fake_llm(
        u(i="pain", q="statement", t="anxious", s=["need_strong"], sl={"age": 7, "pain": ["attention"]}),
        "理解您的担心，7 岁正是练专注力的好时候，可以先带孩子来体验一次～",
    )
    with client.websocket_connect("/ws/app?room=QQQQ&role=cockpit") as cockpit, \
         client.websocket_connect("/ws/app?room=QQQQ&role=parent") as parent:
        parent.send_json({"type": "parent.text", "text": "孩子 7 岁，上课坐不住，我手机 13800001234"})
        reply, _ = recv_until(parent, "advisor.reply")
        assert reply["text"].startswith("理解您的担心") and reply["card"] == "solution"   # 知道年龄且有需求：挂方案卡
        lead = recv_lead(cockpit, lambda m: m["lead"]["stage"] == "价值锚定")
        first_parent = next(m for m in lead["detail"]["conversation"] if m["role"] == "parent")
        assert "138****1234" in first_parent["text"] and first_parent["u"]["t"] == "anxious"
        assert lead["lead"]["title"] == "7 岁 · 专注力" and lead["lead"]["engine"] == "llm"
        assert "专注力不足" in lead["detail"]["profile"]["pains"]
    sent = json.dumps(fake.calls, ensure_ascii=False)
    assert "13800001234" not in sent and "138****1234" in sent    # 交给模型的文本已脱敏
    assert fake.calls[0]["temperature"] == 0.0 and fake.calls[1]["temperature"] == 0.7


def test_price_objection_lowers_budget_and_shows_price_card(fake_llm, client):
    fake_llm(u(i="price", q="statement", t="doubtful", s=["price_objection", "competitor"]))
    with client.websocket_connect("/ws/app?room=RRRR&role=cockpit") as cockpit, \
         client.websocket_connect("/ws/app?room=RRRR&role=parent") as parent:
        parent.send_json({"type": "parent.text", "text": "太贵了吧，别家便宜一半"})
        reply, _ = recv_until(parent, "advisor.reply")
        assert reply["card"] == "price"                             # 价格走代码，不调用回复模型
        lead = recv_lead(cockpit, lambda m: "觉得偏贵" in m["lead"]["tags"])
        assert lead["lead"]["bant"]["budget"] <= 45 and "提到其他机构" in lead["lead"]["tags"]


def test_model_failure_falls_back_to_knowledge(fake_llm, client):
    fake_llm(TimeoutError(), TimeoutError())
    with client.websocket_connect("/ws/app?room=SSSS&role=parent") as parent:
        parent.send_json({"type": "parent.text", "text": "星河校区在哪"})
        reply, _ = recv_until(parent, "advisor.reply")
        assert "星桥路 126 号" in reply["text"] and reply["source"]   # 模型超时：知识库检索兜底（润色也失败，用原文）


def test_unsafe_reply_replaced_by_script(fake_llm, client):
    fake_llm(u(i="course", q="advice", s=["need_medium"]), "我们正课每节 150 元，很划算")
    with client.websocket_connect("/ws/app?room=TTTT&role=parent") as parent:
        parent.send_json({"type": "parent.text", "text": "你们体能课练什么"})
        reply, _ = recv_until(parent, "advisor.reply")
        assert "150" not in reply["text"]                           # 报了价格数字的回复被替换


def test_complaint_goes_to_human_without_reply_model(fake_llm, client):
    fake = fake_llm(u(i="other", q="complaint", t="negative", h=True))
    with client.websocket_connect("/ws/app?room=UUUU&role=cockpit") as cockpit, \
         client.websocket_connect("/ws/app?room=UUUU&role=parent") as parent:
        parent.send_json({"type": "parent.text", "text": "上次老师迟到半小时，我要找负责人"})
        reply, _ = recv_until(parent, "advisor.reply")
        assert "人工课程顾问" in reply["text"]
        lead = recv_lead(cockpit, lambda m: "需人工跟进" in m["lead"]["tags"])
        assert lead["lead"]["engine"] == "llm"
    assert len(fake.calls) == 1                                     # 只调用了理解，没有调用回复模型


# ---------- 实测后补充的修复（2026-10-05） ----------
def test_repair_misplaced_values():
    from app.understanding import parse
    a = parse(u(i="pain", q="advice", t="anxious", s=["need_medium", "medical"], r=["medical"], h=True))
    assert a.s == ["need_medium"] and a.r == ["medical"] and a.h
    b = parse(u(i="complaint", q="complaint", t="negative", s=["time_soon"], h=True))
    assert b.i == "other" and b.q == "complaint" and b.h
    c = parse(u(i="pain", s=["need_strong", "瞎编的信号"], sl={"pain": ["attention", "adhd"], "relation": "uncle"}))
    assert c.s == ["need_strong"] and c.sl.pain == ["attention"] and c.sl.relation is None


def test_repair_wrong_slot_types():
    """评测发现（2026-10-06）：模型把 time_pref 输出成列表时，修复函数曾抛出 TypeError 导致连接中断。"""
    from app.understanding import parse
    a = parse(u(i="schedule", sl={"time_pref": ["weekday_am", "weekend_pm"], "gender": ["m"], "age": [7], "pain": "attention"}))
    assert a.i == "schedule" and a.sl.time_pref is None and a.sl.gender is None and a.sl.age is None and a.sl.pain == []


def test_understand_never_raises_unexpected(fake_llm, monkeypatch):
    import app.understanding as und
    fake_llm(u(i="pain"))
    monkeypatch.setattr(und, "parse", lambda text: (_ for _ in ()).throw(TypeError("意外")))
    with pytest.raises(LLMUnavailable):                              # 意外异常也按"模型不可用"处理，调用方退回剧本
        asyncio.run(understand("x", "y"))


def test_medical_keywords_never_reach_pain_script():
    assert engine.match_text("医生说他是多动症，你们能治好吗") == "medical"
    assert engine.match_text("孩子上课坐不住") == "focus_pain"             # 普通痛点不受影响


def test_promise_guard():
    assert not brain._reply_safe("好的，已记录您的手机号，顾问稍后联系您")
    assert not brain._reply_safe("已经记下您的电话啦")
    assert brain._reply_safe("可以在下方表单留下联系方式，顾问会联系您")
    assert not brain._reply_safe("坚持练习一定能明显改善")
    assert not brain._reply_safe("我们可以帮孩子治好")
    assert brain._reply_safe("很多孩子练习后专注力有提升")


def test_medical_when_reply_model_fails(fake_llm, client):
    fake_llm(u(i="effect", q="advice", t="anxious", s=["need_strong"], r=["medical"]), "坚持上课一定能明显改善")
    with client.websocket_connect("/ws/app?room=VVVV&role=parent") as parent:
        parent.send_json({"type": "parent.text", "text": "孩子确诊了多动症，上课能有帮助吗"})
        reply, _ = recv_until(parent, "advisor.reply")
        assert "专业医生" in reply["text"] and "改善" not in reply["text"]


def test_medical_offline_fallback():
    turn = asyncio.run(brain.think(engine.Session("TEST"), "医生说他是多动症，你们能治好吗", None))   # 模型不可用
    assert turn.node == "medical"


def test_pronoun_normalized(fake_llm):
    fake_llm("听起来他/她精力很足，您一定也挺累的。")
    s = engine.Session("TEST")
    s.parent_says("孩子精力特别旺盛")
    text = asyncio.run(brain._consult(s, brain.Understanding.model_validate_json(u(i="pain"))))
    assert "他/她" not in text and "孩子精力很足" in text


def test_bad_request_does_not_open_breaker(fake_llm):
    class BadRequestError(Exception):
        pass
    fake = fake_llm(*(BadRequestError() for _ in range(5)), "ok")
    for _ in range(5):
        with pytest.raises(LLMUnavailable, match="BadRequestError"):
            asyncio.run(gateway.complete(TaskType.EXTRACTION, []))
    assert gateway.status()["enabled"] and asyncio.run(gateway.complete(TaskType.EXTRACTION, [])) == "ok"
    assert len(fake.calls) == 6                                     # 内容被拒不触发熔断


def test_account_error_still_opens_breaker(fake_llm):
    class BadRequestError(Exception):
        pass
    err = "Error code: 400 - {'error': {'code': 'Arrearage', 'message': 'Access denied, please make sure your account is in good standing.'}}"
    fake = fake_llm(*(BadRequestError(err) for _ in range(5)))
    for _ in range(4):
        with pytest.raises(LLMUnavailable):
            asyncio.run(gateway.complete(TaskType.EXTRACTION, []))
    assert len(fake.calls) == 3 and gateway.status()["reason"] == "熔断中"     # 欠费照常熔断
