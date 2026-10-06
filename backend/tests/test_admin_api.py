"""管理后台阶段 1：鉴权、资料增删改查、修改立即生效、价格与金额校验、删除限制。不联网。"""
import pytest

from app import engine
from app.services import storage_service as st

KEY = "test-admin-key-1234567890"
H = {"X-Admin-Key": KEY}


@pytest.fixture(autouse=True)
def fresh(tmp_path, monkeypatch):
    monkeypatch.setenv("EDU_DB_PATH", str(tmp_path / "admin.db"))
    monkeypatch.setenv("ADMIN_KEY", KEY)
    st.init_db()
    engine.refresh_catalog()
    yield
    monkeypatch.undo()
    engine.refresh_catalog()


def code_id(code: str) -> str:
    return st.get_entity_by_code(code).entity_id


# ---------- 鉴权 ----------
def test_admin_disabled_without_key(client, monkeypatch):
    monkeypatch.delenv("ADMIN_KEY")
    assert client.get("/api/knowledge/entities", headers=H).status_code == 503
    monkeypatch.setenv("ADMIN_KEY", "short")                               # 太短也视为未开启
    assert client.get("/api/knowledge/entities", headers=H).status_code == 503


def test_wrong_or_missing_key(client):
    assert client.get("/api/knowledge/entities").status_code == 401
    assert client.get("/api/knowledge/entities", headers={"X-Admin-Key": KEY + "x"}).status_code == 401
    assert client.put(f"/api/knowledge/entities/{code_id('C03')}", json={"name": "x"}).status_code == 401
    assert client.get("/api/catalog").status_code == 200                   # 家长端接口不受影响


# ---------- 查询 ----------
def test_list_filter_search_and_page(client):
    r = client.get("/api/knowledge/entities", params={"category": "coach", "limit": 3}, headers=H).json()
    assert r["total"] == 10 and len(r["items"]) == 3 and all(i["category"] == "coach" for i in r["items"])
    r = client.get("/api/knowledge/entities", params={"q": "星河"}, headers=H).json()
    assert {i["code"] for i in r["items"]} >= {"CAMPUS-2"}
    item = client.get(f"/api/knowledge/entities/{code_id('F07')}", headers=H).json()
    assert item["origin"] == "file" and "转课" in item["file_questions"] and item["admin_questions"] == []
    assert client.get("/api/knowledge/entities/nope", headers=H).status_code == 404


# ---------- 修改立即生效 ----------
def test_price_change_takes_effect_immediately(client):
    c03 = st.get_entity_by_code("C03")
    attrs = {**c03.attrs, "pricing": {**c03.attrs["pricing"], "unitPriceFen": 25800}}
    r = client.put(f"/api/knowledge/entities/{c03.entity_id}", json={"attrs": attrs}, headers=H)
    assert r.status_code == 200 and r.json()["origin"] == "admin_edited"
    assert client.get("/api/catalog").json()["pricing"]["unitPriceFen"] == 25800        # 价格卡立即变化
    assert engine.CATALOG["pricing"]["unitPriceFen"] == 25800                              # 回复模型提示词也用新数据


def test_text_change_updates_retrieval(client):
    f11 = code_id("F11")
    client.put(f"/api/knowledge/entities/{f11}", json={"body": "家长可以在观摩区旁听每节课的最后 10 分钟。"}, headers=H)
    hit = st.search("家长能旁听吗", record_miss=False).hits[0]
    assert hit.code == "F11" and "观摩区" in hit.context


def test_admin_triggers_merge_and_do_not_mark_edited(client):
    f07 = code_id("F07")
    r = client.put(f"/api/knowledge/entities/{f07}", json={"admin_questions": ["调班"]}, headers=H).json()
    assert r["origin"] == "file"                                          # 只加触发词，不算修改内容
    assert "调班" in r["questions"] and "转课" in r["questions"]           # 文件触发词 + 后台触发词
    assert st.search("想调班", record_miss=False).hits[0].code == "F07"


def test_deactivate_and_activate(client):
    t009 = code_id("T009")
    assert client.post(f"/api/knowledge/entities/{t009}/deactivate", headers=H).json()["is_active"] is False
    assert all(h.code != "T009" for h in st.search("罗老师", record_miss=False).hits)
    assert st.get_entity(t009).origin == "file"                          # 上下架不算修改内容
    assert client.post(f"/api/knowledge/entities/{t009}/activate", headers=H).json()["is_active"] is True


def test_featured_course_deactivated_falls_back(client):
    client.post(f"/api/knowledge/entities/{code_id('C03')}/deactivate", headers=H)
    cat = client.get("/api/catalog").json()
    assert cat["course"]["code"] != "C03" and cat["pricing"]["unitPriceFen"] > 0     # 自动改用其他有价格的课程


# ---------- 新增 / 删除 ----------
def test_create_and_delete_admin_entity(client):
    body = {"category": "faq", "code": "F-ADMIN1", "name": "能开发票吗？", "title": "价格与服务",
            "body": "可以开具普通发票，报名时告诉顾问即可。", "questions": ["开发票"]}
    r = client.post("/api/knowledge/entities", json=body, headers=H)
    assert r.status_code == 201 and r.json()["origin"] == "admin_new"
    assert st.search("能开发票吗？", record_miss=False).hits[0].code == "F-ADMIN1"
    assert client.post("/api/knowledge/entities", json=body, headers=H).status_code == 409   # 编号重复
    assert client.delete(f"/api/knowledge/entities/{r.json()['entity_id']}", headers=H).status_code == 204
    assert st.get_entity_by_code("F-ADMIN1") is None


def test_file_entity_cannot_be_deleted(client):
    assert client.delete(f"/api/knowledge/entities/{code_id('F07')}", headers=H).status_code == 409
    assert st.get_entity_by_code("F07") is not None


# ---------- 校验 ----------
@pytest.mark.parametrize("pricing", [
    {"unitPriceFen": 0, "packages": [{"sessions": 12, "priceFen": 100}]},
    {"unitPriceFen": 23800, "packages": []},
    {"unitPriceFen": 238.5, "packages": [{"sessions": 12, "priceFen": 100}]},
    {"unitPriceFen": 23800, "packages": [{"sessions": 12, "priceFen": -1}]},
])
def test_bad_pricing_rejected(client, pricing):
    c03 = st.get_entity_by_code("C03")
    r = client.put(f"/api/knowledge/entities/{c03.entity_id}", json={"attrs": {**c03.attrs, "pricing": pricing}},
                   headers=H)
    assert r.status_code == 422 and st.get_entity(c03.entity_id).attrs["pricing"] == c03.attrs["pricing"]


@pytest.mark.parametrize("field, value", [
    ("body", "单次 238 元，24 次课包 4,980 元"), ("name", "限时 99 元体验"), ("admin_questions", ["198元的课"]),
])
def test_amount_in_text_rejected(client, field, value):
    r = client.put(f"/api/knowledge/entities/{code_id('C03')}", json={field: value}, headers=H)
    assert r.status_code == 422 and "价格" in r.json()["detail"]


def test_trial_price_allowed_in_text(client):
    r = client.put(f"/api/knowledge/entities/{code_id('F04')}", json={"body": "首次到店可购买 9.9 元体验课。"}, headers=H)
    assert r.status_code == 200


# ---------- 阶段 2：盲区补录 ----------
from app import realtime  # noqa: E402


def gap_id(query: str) -> int:
    st.record_gap(query, 0.1)
    return next(g.id for g in st.list_gaps(status=None, limit=100) if g.query == query)


def test_list_gaps_paged(client):
    for q in ("能开发票吗？", "有停车位吗？", "上课管午饭吗？"):
        gap_id(q)
    st.record_gap("有停车位吗？", 0.1)                                         # 出现两次，排在前面
    r = client.get("/api/knowledge/gaps", params={"limit": 2}, headers=H).json()
    assert r["total"] == 3 and len(r["items"]) == 2 and r["items"][0]["query"] == "有停车位吗？"
    assert client.get("/api/knowledge/gaps", params={"status": "resolved"}, headers=H).json()["total"] == 0
    assert client.get("/api/knowledge/gaps").status_code == 401


def test_answer_gap_creates_faq_and_resolves(client):
    gid = gap_id("能开发票吗？")
    r = client.post(f"/api/knowledge/gaps/{gid}/answer", headers=H,
                    json={"answer": "可以开具普通发票，报名时告诉顾问即可。", "label": "价格与服务",
                          "extra_questions": ["开发票"]})
    assert r.status_code == 200
    entity = r.json()["entity"]
    assert entity["code"].startswith("FA-") and entity["origin"] == "admin_new" and entity["category"] == "faq"
    assert st.get_gap(gid).status == "resolved"
    hit = st.search("你们能开发票吗", record_miss=False).hits[0]
    assert hit.code == entity["code"] and hit.citation.locator == "常见问题·价格与服务"
    again = client.post(f"/api/knowledge/gaps/{gid}/answer", headers=H, json={"answer": "x"})
    assert again.status_code == 409                                           # 已解决的不能再补录


def test_answer_same_question_again_points_to_existing(client):
    """同一问题已有问答（如盲区重新打开后又写答案）：409，带上那条问答，页面据此引导去关联或修改。"""
    first = gap_id("能开收据吗")
    made = client.post(f"/api/knowledge/gaps/{first}/answer", headers=H, json={"answer": "能开，需要线下办理。"}).json()
    client.post(f"/api/knowledge/gaps/{first}/reopen", headers=H)
    r = client.post(f"/api/knowledge/gaps/{first}/answer", headers=H, json={"answer": "111"})
    assert r.status_code == 409
    detail = r.json()["detail"]
    assert "关联已有资料" in detail["message"]
    assert detail["existing"]["entity_id"] == made["entity"]["entity_id"] and detail["existing"]["code"].startswith("FA-")
    assert st.get_gap(first).status == "open"
    linked = client.post(f"/api/knowledge/gaps/{first}/link", headers=H, json={"entity_id": detail["existing"]["entity_id"]})
    assert linked.status_code == 200 and st.get_gap(first).status == "resolved"


def test_answer_gap_validation(client):
    gid = gap_id("我想问一下你们那边" + "很长的问题" * 10 + "怎么办")
    assert client.post(f"/api/knowledge/gaps/{gid}/answer", headers=H, json={"answer": "好的"}).status_code == 422
    gid2 = gap_id("暑假班多少钱？")
    r = client.post(f"/api/knowledge/gaps/{gid2}/answer", headers=H, json={"answer": "暑假班 1,980 元"})
    assert r.status_code == 422 and st.get_gap(gid2).status == "open"         # 不能写金额，盲区保持待处理
    assert client.post("/api/knowledge/gaps/99999/answer", headers=H, json={"answer": "x"}).status_code == 404


def test_link_gap_adds_trigger(client):
    gid = gap_id("上两节课就能看出变化？")
    f15 = st.get_entity_by_code("F15")
    r = client.post(f"/api/knowledge/gaps/{gid}/link", headers=H, json={"entity_id": f15.entity_id})
    assert r.status_code == 200
    after = st.get_entity_by_code("F15")
    assert "上两节课就能看出变化？" in after.admin_questions and after.origin == "file"   # 加触发词不算修改内容
    assert st.get_gap(gid).status == "resolved"
    assert st.search("上两节课就能看出变化？", record_miss=False).hits[0].code == "F15"


def test_link_gap_rejects_missing_or_inactive(client):
    gid = gap_id("韩教练还在吗？")
    assert client.post(f"/api/knowledge/gaps/{gid}/link", headers=H, json={"entity_id": "nope"}).status_code == 404
    t007 = code_id("T007")
    client.post(f"/api/knowledge/entities/{t007}/deactivate", headers=H)
    assert client.post(f"/api/knowledge/gaps/{gid}/link", headers=H, json={"entity_id": t007}).status_code == 409
    assert st.get_gap(gid).status == "open"


def test_also_answered_hint(client):
    first, second = gap_id("能开发票吗？"), gap_id("开发票要提前说吗？")
    r = client.post(f"/api/knowledge/gaps/{first}/answer", headers=H,
                    json={"answer": "可以开具普通发票。", "extra_questions": ["开发票"]}).json()
    assert [m["gap_id"] for m in r["also_answered"]] == [second]              # 只提示
    assert st.get_gap(second).status == "open"                                # 不自动处理


def test_resolve_reopen_delete(client):
    gid = gap_id("Wi-Fi 密码多少？")
    assert client.post(f"/api/knowledge/gaps/{gid}/resolve", headers=H).json()["status"] == "resolved"
    assert client.post(f"/api/knowledge/gaps/{gid}/reopen", headers=H).json()["status"] == "open"
    assert client.delete(f"/api/knowledge/gaps/{gid}", headers=H).status_code == 204
    assert st.get_gap(gid) is None
    assert client.delete(f"/api/knowledge/gaps/{gid}", headers=H).status_code == 404


def test_answer_gap_rolls_back(monkeypatch):
    gid = gap_id("能刷医保卡吗？")

    def boom(*_):
        raise RuntimeError("切片重建失败")
    monkeypatch.setattr(st, "_rebuild_summary", boom)
    with pytest.raises(RuntimeError):
        st.answer_gap(gid, "能刷医保卡吗？", "不支持。", "价格与服务", [])
    assert st.get_gap(gid).status == "open"                                  # 整体回滚：没有半截状态
    assert not [e for e in st.list_entities(category="faq", limit=100)[0] if e.name == "能刷医保卡吗？"]


def test_closed_loop_end_to_end(client, monkeypatch):
    """家长问 → 盲区 → 驾驶舱预警 → 教务补录 → 驾驶舱刷新 → 家长再问能答上（带出处）。"""
    monkeypatch.setattr(realtime, "PER_SECOND", 100)
    monkeypatch.setattr(realtime, "TYPING_DELAY", 0)
    monkeypatch.setattr(realtime, "ANALYSIS_DELAY", 0)
    realtime.rooms.clear()
    realtime.ip_connections.clear()

    def wait_for(ws, check, limit=40):
        for _ in range(limit):
            m = ws.receive_json()
            if check(m):
                return m
        raise AssertionError("没有收到期望的消息")

    q = "能开增值税发票吗？"
    with client.websocket_connect("/ws/app?room=K2PQ&role=cockpit") as cockpit, \
         client.websocket_connect("/ws/app?room=K2PQ&role=parent") as parent:
        parent.send_json({"type": "parent.start"})
        parent.send_json({"type": "parent.text", "text": q})
        reply = wait_for(parent, lambda m: m["type"] == "advisor.reply" and m["text"] and not m.get("source")
                         and "记下" in m["text"])
        assert reply["source"] is None
        wait_for(cockpit, lambda m: m["type"] == "misses.update" and any(i["q"] == q for i in m["items"]))

        gid = next(g.id for g in st.list_gaps(limit=100) if g.query == q)
        r = client.post(f"/api/knowledge/gaps/{gid}/answer", headers=H,
                        json={"answer": "可以开具增值税普通发票，报名时把开票信息告诉顾问。", "label": "价格与服务"})
        assert r.status_code == 200
        wait_for(cockpit, lambda m: m["type"] == "misses.update" and all(i["q"] != q for i in m["items"]))

        parent.send_json({"type": "parent.text", "text": q})
        again = wait_for(parent, lambda m: m["type"] == "advisor.reply" and m.get("source"))
        assert "增值税普通发票" in again["text"] and again["source"] == "常见问题·价格与服务"


# ---------- 阶段 3：关联资料的候选推荐 ----------
def test_search_candidates(client):
    r = client.get("/api/knowledge/search", params={"q": "上两节课就能看出变化", "k": 3}, headers=H)
    assert r.status_code == 200 and 1 <= len(r.json()) <= 3
    assert {"entity_id", "code", "name", "category", "score", "public", "snippet"} <= set(r.json()[0])
    internal = client.get("/api/knowledge/search", params={"q": "上课时间如何安排"}, headers=H).json()
    assert any(c["code"] == "F10" and c["public"] is False for c in internal)        # 内部资料也列出并标出
    assert st.list_gaps(limit=100) == []                                               # 推荐不记盲区
    assert client.get("/api/knowledge/search", params={"q": "x"}).status_code == 401


# ---------- 安全：所有管理接口都要密钥（以后新增接口忘了加鉴权，这里会失败） ----------
def test_every_admin_route_requires_key(client):
    from app.main import app
    paths = app.openapi()["paths"]                                          # 接口文档里的全部接口（含子路由）
    routes = [(m.upper(), path) for path, ops in paths.items() if path.startswith("/api/knowledge") for m in ops]
    assert len(routes) >= 20                                                # 资料、盲区、上传、解析、草稿
    for method, path in routes:
        url = path.replace("{entity_id}", "x").replace("{gap_id}", "1").replace("{file_id}", "x").replace("{draft_id}", "x")
        assert "{" not in url, path
        for headers in ({}, {"X-Admin-Key": "wrong-key-wrong-key-123"}):
            status = client.request(method, url, headers=headers).status_code
            assert status == 401, (method, path, headers, status)


def test_admin_key_never_echoed(client):
    """密钥不会出现在任何响应里（错误提示、状态接口）。"""
    for r in (client.get("/api/knowledge/entities", headers={"X-Admin-Key": "wrong-key-wrong-key-123"}),
              client.get("/api/llm/status"), client.get("/api/knowledge/entities", headers=H)):
        assert KEY not in r.text and "wrong-key-wrong-key-123" not in r.text
