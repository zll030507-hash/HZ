"""应用通道 /ws/app、前端托管和排查通道（使用 FastAPI 的测试客户端，不需要启动服务）。"""
import contextlib

import pytest
from starlette.websockets import WebSocketDisconnect

from app import realtime
from app.main import STATIC_DIR, app


@pytest.fixture(autouse=True)
def fast_and_clean(monkeypatch):
    monkeypatch.setattr(realtime, "TYPING_DELAY", 0)
    monkeypatch.setattr(realtime, "ANALYSIS_DELAY", 0)
    monkeypatch.setattr(realtime, "PER_SECOND", 100)   # 测试去掉了等待时间，连续发送会触发限流；限流由专门的测试验证
    realtime.rooms.clear()
    realtime.ip_connections.clear()
    yield
    realtime.rooms.clear()
    realtime.ip_connections.clear()


def recv_until(ws, kind, limit=30):
    """一直读到指定类型的消息为止，返回 (该消息, 之前读到的所有消息)。"""
    seen = []
    for _ in range(limit):
        msg = ws.receive_json()
        if msg["type"] == kind:
            return msg, seen
        seen.append(msg)
    raise AssertionError(f"没有收到 {kind}，收到的是 {[m['type'] for m in seen]}")


def recv_lead(ws, check, limit=30):
    """一直读到满足条件的 lead.update 为止。"""
    for _ in range(limit):
        msg, _ = recv_until(ws, "lead.update")
        if check(msg):
            return msg
    raise AssertionError("没有收到满足条件的 lead.update")


# ---------- 联动 ----------
def test_full_flow_links_parent_and_cockpit(client):
    with client.websocket_connect("/ws/app?room=AB2C&role=cockpit") as cockpit, \
         client.websocket_connect("/ws/app?room=AB2C&role=parent") as parent:
        parent.send_json({"type": "parent.start"})
        welcome, _ = recv_until(parent, "advisor.reply")
        assert welcome["text"].startswith("您好") and len(welcome["chips"]) == 3

        parent.send_json({"type": "parent.chip", "label": "孩子上课总坐不住"})
        recv_until(parent, "advisor.typing")
        reply, _ = recv_until(parent, "advisor.reply")
        assert "几岁" in reply["text"]
        first = recv_lead(cockpit, lambda m: "上课坐不住" in m["lead"]["tags"])   # 首次发言：线索出现
        assert first["lead"]["id"] == "LIVE-AB2C"

        parent.send_json({"type": "parent.chip", "label": "7～8 岁"})
        reply, _ = recv_until(parent, "advisor.reply")
        assert reply["card"] == "solution"
        update = recv_lead(cockpit, lambda m: m["lead"]["stage"] == "价值锚定")
        assert update["lead"]["title"] == "7～8 岁 · 专注力"
        assert update["lead"]["grade"] == "B" and update["detail"]["playbook"] is not None

        parent.send_json({"type": "parent.lead", "phoneMasked": "138****0000", "slot": "周日上午"})
        reply, _ = recv_until(parent, "advisor.reply")
        assert reply["card"] == "booked"
        booked = recv_lead(cockpit, lambda m: m["lead"]["phoneLeft"])
        assert booked["lead"]["grade"] == "A"
        stats, _ = recv_until(cockpit, "stats.update")
        assert stats["total"] == {"visits": 1, "dialogs": 1, "plans": 1, "phones": 1, "bookings": 1}
        assert "13800000000" not in str(booked)                # 完整号码从未到达后端

        parent.send_json({"type": "parent.start"})             # 重置场景：驾驶舱移除实时线索
        clear, _ = recv_until(cockpit, "lead.clear")
        assert clear["id"] == "LIVE-AB2C"


def test_resume_keeps_session_and_reset_clears_it(client):
    with client.websocket_connect("/ws/app?room=MMMM&role=cockpit") as cockpit,          client.websocket_connect("/ws/app?room=MMMM&role=parent") as parent:
        parent.send_json({"type": "parent.start", "silent": True})
        parent.send_json({"type": "parent.chip", "label": "想了解体能课"})
        recv_until(parent, "advisor.reply")
        parent.send_json({"type": "parent.start", "silent": True, "resume": True})   # 重连恢复：不清空
        cockpit.send_json({"type": "cockpit.hello"})
        snap = recv_lead(cockpit, lambda m: "课程内容" in m["detail"]["profile"]["focus"])
        assert snap["detail"]["conversation"][0]["text"].startswith("您好")       # 静默开始也记入欢迎语
        parent.send_json({"type": "parent.start", "silent": True})                  # 重置场景：清空
        clear, _ = recv_until(cockpit, "lead.clear")
        assert clear["id"] == "LIVE-MMMM"


def test_rooms_are_isolated(client):
    with client.websocket_connect("/ws/app?room=AAAA&role=parent") as parent_a, \
         client.websocket_connect("/ws/app?room=BBBB&role=cockpit") as cockpit_b:
        recv_until(cockpit_b, "room.peers")
        parent_a.send_json({"type": "parent.chip", "label": "孩子上课总坐不住"})
        recv_until(parent_a, "advisor.reply")
        cockpit_b.send_json({"type": "cockpit.hello"})
        _, seen = recv_until(cockpit_b, "room.peers")
        assert not [m for m in seen if m["type"] in ("lead.update", "stats.update", "advisor.typing")]


def test_cockpit_joining_late_gets_snapshot(client):
    with client.websocket_connect("/ws/app?room=CCCC&role=parent") as parent:
        parent.send_json({"type": "parent.chip", "label": "想了解体能课"})
        recv_until(parent, "advisor.reply")
        with client.websocket_connect("/ws/app?room=CCCC&role=cockpit") as cockpit:
            lead, _ = recv_until(cockpit, "lead.update")
            assert lead["lead"]["title"] == "新访客 · 体能课" or lead["lead"]["title"].endswith("咨询中")
            stats, _ = recv_until(cockpit, "stats.update")
            assert stats["total"]["visits"] == 1


# ---------- 输入检查与频率限制 ----------
def test_rejects_full_phone_and_long_text(client):
    with client.websocket_connect("/ws/app?room=DDDD&role=parent") as parent:
        parent.send_json({"type": "parent.lead", "phoneMasked": "13800000000", "slot": "周日上午"})
        err, _ = recv_until(parent, "error")
        assert err["code"] == "bad_request"
        parent.send_json({"type": "parent.text", "text": "字" * 201})
        err, _ = recv_until(parent, "error")
        assert err["code"] == "text_too_long"
        parent.send_text("x" * 3000)
        err, _ = recv_until(parent, "error")
        assert err["code"] == "message_too_large"
        parent.send_json({"type": "parent.chip", "label": "不存在"})
        err, _ = recv_until(parent, "error")
        assert err["code"] == "bad_request"


def test_rate_limit_then_disconnect(client, monkeypatch):
    monkeypatch.setattr(realtime, "PER_SECOND", 3)
    with client.websocket_connect("/ws/app?room=EEEE&role=cockpit") as cockpit:
        for _ in range(4):
            cockpit.send_json({"type": "cockpit.hello"})
        err, _ = recv_until(cockpit, "error")
        assert err["code"] == "rate_limited"
        for _ in range(15):
            cockpit.send_json({"type": "cockpit.hello"})
        with pytest.raises(WebSocketDisconnect):
            for _ in range(60):
                cockpit.receive_json()


def test_ping_is_not_rate_limited(client):
    with client.websocket_connect("/ws/app?room=FFFF&role=parent") as parent:
        recv_until(parent, "room.peers")
        for i in range(10):
            parent.send_json({"type": "ping", "id": i})
        for i in range(10):
            assert recv_until(parent, "pong")[0]["id"] == i


def test_bad_room_and_role_rejected(client):
    for url in ("/ws/app?room=abc&role=parent", "/ws/app?room=GGGG&role=admin", "/ws/app?room=0OIL&role=parent"):
        with client.websocket_connect(url) as ws:
            assert ws.receive_json()["code"] == "bad_request"


def test_per_ip_connection_limit(client):
    with contextlib.ExitStack() as stack:
        for _ in range(realtime.PER_IP):
            stack.enter_context(client.websocket_connect("/ws/app?room=HHHH&role=cockpit"))
        with client.websocket_connect("/ws/app?room=HHHH&role=cockpit") as extra:
            assert extra.receive_json()["code"] == "too_many_connections"


def test_room_limit(client, monkeypatch):
    monkeypatch.setattr(realtime, "MAX_ROOMS", 1)
    with client.websocket_connect("/ws/app?room=JJJJ&role=cockpit"):
        with client.websocket_connect("/ws/app?room=KKKK&role=cockpit") as extra:
            assert extra.receive_json()["code"] == "too_many_rooms"


# ---------- 前端托管与排查通道 ----------
@pytest.mark.skipif(not (STATIC_DIR / "index.html").exists(), reason="前端尚未构建")
def test_spa_fallback(client):
    for path in ("/", "/kiosk", "/cockpit", "/something/else"):
        res = client.get(path)
        assert res.status_code == 200 and '<div id="app">' in res.text
    assert client.get("/assets/not-exist.js").status_code == 404
    assert '<div id="app">' in client.get("/..%2F..%2FHZ.md").text      # 越界路径只会得到首页
    assert client.get("/probe/").status_code == 200


def test_probe_channel_unchanged(client):
    with client.websocket_connect("/ws?role=parent") as ws:
        ws.send_json({"type": "msg", "id": "t1", "data": "排查"})
        echo = ws.receive_json()
        assert echo["type"] == "echo" and echo["data"] == "排查"
