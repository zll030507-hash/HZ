"""知识库接入对话：路由规则、润色只改说法、盲区记录、会话记录、驾驶舱盲区推送。不联网（模型用假的或不可用）。"""
import asyncio
import time

import pytest

from app import brain, engine, realtime
from app.services import storage_service as st
from app.understanding import Understanding


@pytest.fixture(autouse=True)
def relaxed_rate_limit(monkeypatch):
    """端到端测试连续发送，放宽每秒限流（限流由 test_realtime.py 专门验证），并去掉等待时间。"""
    monkeypatch.setattr(realtime, "PER_SECOND", 100)
    monkeypatch.setattr(realtime, "TYPING_DELAY", 0)
    monkeypatch.setattr(realtime, "ANALYSIS_DELAY", 0)
    realtime.rooms.clear()
    realtime.ip_connections.clear()


def U(**kw) -> Understanding:
    base = {"v": 1, "i": "policy", "i2": None, "q": "process", "u": 1, "t": "neutral", "s": [], "r": [], "h": False}
    return Understanding.model_validate({**base, **kw})


def think(text: str, u: Understanding | None, monkeypatch) -> brain.Turn:
    async def fake_understand(session, t):
        return u
    monkeypatch.setattr(brain, "_understand", fake_understand)
    return asyncio.run(brain.think(engine.Session("TEST"), text, None))


def gap_queries() -> set[str]:
    return {g.query for g in st.list_gaps(limit=100)}


# ---------- 有理解结果 ----------
def test_policy_question_answered_from_knowledge(monkeypatch):
    turn = think("转课到跳绳班行不行", U(), monkeypatch)
    assert turn.node is None and turn.source == "常见问题·试听与报名" and "更换" in turn.reply
    assert not turn.gap


def test_price_intent_keeps_price_card_and_answers_from_knowledge(monkeypatch):
    turn = think("买 48 次的有效期多长", U(i="price", q="fact", s=["asked_price"]), monkeypatch)
    assert turn.node == "price" and turn.card == "price"              # 价格卡照常给出
    assert "12 个月" in turn.reply and turn.source                      # 资料回答代替剧本话术


def test_price_question_without_knowledge_uses_script_and_no_gap(monkeypatch):
    turn = think("一节课多少钱呀", U(i="price", q="fact", s=["asked_price"]), monkeypatch)
    assert turn.node == "price" and turn.source is None and not turn.gap
    assert "一节课多少钱呀" not in gap_queries()                        # 有价格卡回答，不算盲区


def test_location_miss_goes_to_human_and_records_gap(monkeypatch):
    turn = think("开车去有停车位吗", U(i="location", q="fact"), monkeypatch)
    assert turn.node == "fallback" and turn.gap and "开车去有停车位吗" in gap_queries()


def test_safety_routes_skip_knowledge(monkeypatch):
    turn = think("能退钱吗，你们再不退我就投诉", U(q="complaint", t="negative", h=True), monkeypatch)
    assert turn.node == "human" and turn.source is None and not turn.gap
    turn = think("医生说孩子有多动症，能退课吗", U(r=["medical"], h=True), monkeypatch)
    assert turn.node == "medical" and turn.source is None


def test_chitchat_is_not_retrieved_or_recorded(monkeypatch):
    turn = think("好的谢谢你呀", U(i="chitchat", q="statement"), monkeypatch)
    assert turn.source is None and not turn.gap and "好的谢谢你呀" not in gap_queries()


def test_linked_question_answered_across_categories(monkeypatch):
    """实测问题：「有停车位吗」关联到政策类的「停车规则」后，家长再问仍被判为校区类、只查机构和校区，答不上。
    原话整句命中某条资料的触发词时不限类别回答。"""
    from app.schemas.knowledge import EntityIn
    entity = st.create_entity(EntityIn(category="policy", name="停车规则", body="星河校区地下停车场可免费停车 2 小时。",
                                       questions=["有停车位吗"]))
    try:
        turn = think("有停车位吗", U(i="location", q="fact"), monkeypatch)
        assert "免费停车 2 小时" in turn.reply and turn.source and not turn.gap
    finally:
        st.delete_entity(entity.entity_id, hard=True)


def test_price_intent_non_price_knowledge_has_no_price_card(monkeypatch):
    """实测问题：小模型把"能开发票吗"判为价格意图，答案对了却多挂一张价格卡。命中的资料与价格无关时不挂卡。"""
    from app.schemas.knowledge import EntityIn
    entity = st.create_entity(EntityIn(category="policy", name="发票规则", body="报名缴费后可开具电子普通发票。",
                                       questions=["能开发票吗"], attrs={"locator": "导入·秋季手册.pdf·第2页"}))
    try:
        turn = think("能开发票吗", U(i="price", q="fact", s=["asked_price"]), monkeypatch)
        assert "电子普通发票" in turn.reply and turn.card is None and turn.node is None
    finally:
        st.delete_entity(entity.entity_id, hard=True)


def test_trigger_match_needs_whole_sentence():
    assert st.trigger_match("怎么请假").code == "P-ATT"                        # 原话就是触发词
    assert st.trigger_match("老师会不会经常请假，换老师怎么办") is None         # 短触发词顺带出现在长句里，不算
    assert st.trigger_match("") is None


def test_unknown_course_question_falls_through_to_reply_model(monkeypatch):
    """课程类查不到时不直接转人工，照旧交给回复模型；回复模型也不可用、最后用了兜底话术时，记入盲区。"""
    async def consult(task, messages):                                     # 回复模型可用
        return "我们暂时没有击剑课，目前有体能、专注力、感统和羽毛球等课程～"
    monkeypatch.setattr(brain.gateway, "complete", consult)
    turn = think("有没有击剑课", U(i="course", q="fact"), monkeypatch)
    assert turn.node is None and turn.source is None and not turn.gap


def test_unknown_course_question_recorded_when_falling_back(monkeypatch):
    turn = think("有没有马术课", U(i="course", q="fact"), monkeypatch)    # 回复模型不可用 → 兜底话术
    assert turn.node == "fallback" and turn.gap and "有没有马术课" in gap_queries()


def test_other_intent_question_miss_records_gap(monkeypatch):
    """"能开发票吗"被判为"其他"（意图列表里没有这一类）：不限类别检索，查不到兜底并如实记入盲区。"""
    turn = think("能开收据吗", U(i="other", q="fact"), monkeypatch)
    assert turn.node == "fallback" and turn.gap and "能开收据吗" in gap_queries()


def test_other_intent_question_answered_from_all_knowledge(monkeypatch):
    turn = think("星河校区在哪", U(i="other", q="fact"), monkeypatch)
    assert "星桥路 126 号" in turn.reply and turn.source and not turn.gap


@pytest.mark.parametrize("u", [U(i="other", q="fact", r=["offtopic"]),     # 与业务无关
                               U(i="other", q="statement"),                # 陈述
                               U(i="other", q="advice")])                  # 建议类：不算知识提问
def test_other_intent_not_question_not_recorded(monkeypatch, u):
    turn = think("附近有什么好吃的", u, monkeypatch)
    assert turn.node == "fallback" and not turn.gap and "附近有什么好吃的" not in gap_queries()


# ---------- 没有理解结果（模型不可用） ----------
def test_no_understanding_answers_from_knowledge(monkeypatch):
    turn = think("星河校区在哪", None, monkeypatch)
    assert "星桥路 126 号" in turn.reply and turn.source and turn.node is None


def test_no_understanding_question_miss_records_gap(monkeypatch):
    turn = think("你们有接送服务吗？", None, monkeypatch)
    assert turn.node == "fallback" and turn.gap and "你们有接送服务吗？" in gap_queries()


def test_no_understanding_non_question_not_recorded(monkeypatch):
    turn = think("好的我知道了", None, monkeypatch)
    assert turn.node == "fallback" and not turn.gap and "好的我知道了" not in gap_queries()


def test_no_understanding_keeps_safety_templates(monkeypatch):
    assert think("医生说他是多动症", None, monkeypatch).node == "medical"
    assert think("我要找你们负责人", None, monkeypatch).node == "human"


# ---------- 润色：只改说法 ----------
@pytest.fixture
def fake_polish(monkeypatch):
    def install(output):
        async def complete(task, messages):
            assert "标准答案" in messages[0]["content"]
            return output
        monkeypatch.setattr(brain.gateway, "complete", complete)
    return install


def test_polish_used_when_facts_kept(monkeypatch, fake_polish):
    original = st.answer_text(st.get_entity_by_code("P-ATT").entity_id)
    fake_polish("理解您的安排～请假规则是这样的：集体课需至少提前 4 小时请假，可不计课时并安排补课；"
                "未按时请假或未到课，默认消耗 1 次课时；补课原则上需在请假后 30 天内完成；"
                "因病、迁居等特殊原因，可凭证明申请 1—3 个月延期。")
    turn = think("请假要提前多久说", U(), monkeypatch)
    assert turn.reply.startswith("理解您的安排") and turn.reply != original


@pytest.mark.parametrize("bad", [
    "理解您的安排～集体课需要提前请假，可以补课哦。",                                # 删掉了数字
    "理解您的安排～集体课需至少提前 4 小时请假，12 次课包 1,880 元，补课 30 天内，延期 1—3 个月，默认消耗 1 次。",  # 多了数字和价格
])
def test_polish_rejected_when_facts_changed(monkeypatch, fake_polish, bad):
    fake_polish(bad)
    turn = think("请假要提前多久说", U(), monkeypatch)
    assert turn.reply == st.answer_text(st.get_entity_by_code("P-ATT").entity_id)   # 退回资料原文


def test_polish_must_keep_campus_name(monkeypatch, fake_polish):
    fake_polish("您好～我们在海州市星河区星桥路 126 号，欢迎来玩！")              # 丢了"星河校区"这个名称
    turn = think("星河校区在哪", U(i="location", q="fact"), monkeypatch)
    assert "星河校区" in turn.reply and turn.reply == st.answer_text(st.get_entity_by_code("CAMPUS-2").entity_id)


# ---------- 端到端：出处、会话记录、驾驶舱盲区推送 ----------
def wait_for(ws, check, limit=30):
    """读消息直到满足条件；读够 limit 条还没有就失败（不会一直等下去）。"""
    for _ in range(limit):
        msg = ws.receive_json()
        if check(msg):
            return msg
    raise AssertionError("没有收到期望的消息")


def test_end_to_end_source_chat_history_and_misses(client):
    with client.websocket_connect("/ws/app?room=KBKB&role=cockpit") as cockpit, \
         client.websocket_connect("/ws/app?room=KBKB&role=parent") as parent:
        parent.send_json({"type": "parent.start"})
        parent.send_json({"type": "parent.text", "text": "星河校区在哪"})
        reply = wait_for(parent, lambda m: m["type"] == "advisor.reply" and m.get("source"))
        assert "星桥路" in reply["text"]

        parent.send_json({"type": "parent.text", "text": "能开发票吗？"})
        misses = wait_for(cockpit, lambda m: m["type"] == "misses.update"
                          and any(i["q"] == "能开发票吗？" for i in m["items"]))
        assert all({"q", "count"} <= set(i) for i in misses["items"])

        parent.send_json({"type": "parent.lead", "phoneMasked": "138****0000", "slot": "周六上午"})
        wait_for(parent, lambda m: m["type"] == "advisor.reply" and m["card"] == "booked")
        wait_for(cockpit, lambda m: m["type"] == "lead.update" and m["lead"]["phoneLeft"])

    rows = []
    for _ in range(40):                              # 写库在分析推送之后进行，最多等 2 秒
        with st.connect() as conn:                   # 会话编号以房间号开头
            rows = conn.execute("SELECT role, text, phone_masked FROM chat_history WHERE session_id LIKE 'KBKB-%' "
                                "ORDER BY id").fetchall()
        if any(r["phone_masked"] == "138****0000" for r in rows):
            break
        time.sleep(0.05)
    texts = [r["text"] for r in rows]
    assert "星河校区在哪" in texts and any("星桥路" in t for t in texts)
    assert any(r["phone_masked"] == "138****0000" for r in rows)


@pytest.mark.parametrize("bad", [
    "您好～星河校区在海州市星河区星桥路 126 号，交通挺方便的！",                       # 编造交通情况（实测出现过）
    "您问的是星河校区呀～它在海州市星河区星桥路 126 号，位置挺方便的。",                # 实测出现过
    "您好～星河校区在海州市星河区星桥路 126 号，欢迎先来上体验课！",                     # 擅自推销体验课
    "您好～星河校区在海州市星河区星桥路 126 号，羽毛球启蒙班就在这里上～",               # 原文没有的课程名
])
def test_polish_rejected_when_adding_claims_without_numbers(monkeypatch, fake_polish, bad):
    """不含新数字的编造，数字检查拦不住，要靠"不能出现原文没有的说法 / 名称"这一道检查。"""
    fake_polish(bad)
    turn = think("星河校区在哪", U(i="location", q="fact"), monkeypatch)
    assert turn.reply == st.answer_text(st.get_entity_by_code("CAMPUS-2").entity_id)


def test_polish_rejected_when_inventing_class(monkeypatch, fake_polish):
    fake_polish("理解您的用心！还没开始上课的话，可以随时申请转到跳绳班；已经开课的话，需要评估剩余课时、课程差价及班级名额哦～")
    turn = think("转课到跳绳班行不行", U(), monkeypatch)
    assert "跳绳班" not in turn.reply                                     # 澄星没有跳绳班，用原文


def test_end_to_end_session_tier_follows_booking(client):
    """预约后会话进入"要跟进"档（30 天）；摘要在每轮分析之后写入。"""
    with client.websocket_connect("/ws/app?room=T2ER&role=cockpit") as cockpit, \
         client.websocket_connect("/ws/app?room=T2ER&role=parent") as parent:
        parent.send_json({"type": "parent.start"})
        parent.send_json({"type": "parent.lead", "phoneMasked": "139****1111", "slot": "周日下午"})
        wait_for(cockpit, lambda m: m["type"] == "lead.update" and m["lead"]["phoneLeft"])
        row = None
        for _ in range(40):                                              # 写库在分析推送之后进行，最多等 2 秒
            with st.connect() as conn:
                row = conn.execute("SELECT * FROM chat_sessions WHERE session_id LIKE 'T2ER-%'").fetchone()
            if row:
                break
            time.sleep(0.05)
    assert row and row["tier"] == "followup" and row["phone_left"] == 1 and row["booked"] == 1
