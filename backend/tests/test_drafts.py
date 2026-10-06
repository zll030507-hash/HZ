"""管理后台阶段 6：人工确认入库。编辑后重新审核、必须处理的问题拦住入库、新建入库（编号、出处、上下架、家长端可检索）、
两种合并方式、放弃与撤销、文件状态、重复操作、入库后方案卡数据与"可能也已解决"提示。不调用模型。"""
import json
import uuid

import pytest

from app import engine
from app.services import parse_service as ps
from app.services import storage_service as st
from app.services import upload_service as up

KEY = "test-admin-key-1234567890"
H = {"X-Admin-Key": KEY}
SOURCE = "【第1页】\n请假须知：请提前 6 小时请假。\n暑期训练营：单次 150 元，12 次课包 1680 元。\n能开发票吗：可以开普通发票。"

DRAFTS = {
    "leave": {"category": "policy", "name": "暑期请假须知", "body": "请提前 6 小时请假。", "questions": ["暑期怎么请假"]},
    "money": {"category": "faq", "name": "训练营多少钱？", "body": "一期 1680 元。", "questions": ["训练营价格"]},
    "camp": {"category": "course", "name": "暑期训练营", "title": "提升专注", "body": "12 次课。", "questions": ["暑期班"],
             "attrs": {"pricing": {"unitPriceFen": 15000, "packages": [{"sessions": 12, "priceFen": 168000}]}}},
    "invoice": {"category": "faq", "name": "能开发票吗？", "body": "可以开普通发票。", "questions": ["开票"]},
}


@pytest.fixture(autouse=True)
def fresh(tmp_path, monkeypatch):
    monkeypatch.setenv("EDU_DB_PATH", str(tmp_path / "drafts.db"))
    monkeypatch.setenv("KB_UPLOAD_DIR", str(tmp_path / "kb-uploads"))
    monkeypatch.setenv("ADMIN_KEY", KEY)
    st.init_db()
    engine.refresh_catalog()
    yield
    monkeypatch.undo()
    engine.refresh_catalog()


@pytest.fixture
def made():
    """一个已解析的文件和四条草稿（直接写库，等同于阶段 5 的结果）。返回 {名字: draft_id} 和 file_id。"""
    file_id = uuid.uuid4().hex
    root = up.upload_root()
    (root / "b1").mkdir(parents=True)
    (root / "b1" / f"{file_id}.pdf").write_bytes(b"%PDF-1.4")
    ids = {}
    with st.connect() as conn:
        conn.execute("INSERT INTO kb_uploads VALUES (?, 'b1', '暑期手册.pdf', 'pdf', 8, ?, ?, 'parsed', NULL, '2026-10-06')",
                     (file_id, uuid.uuid4().hex, f"b1/{file_id}.pdf"))
        for n, (name, payload) in enumerate(DRAFTS.items(), 1):
            entity = ps.normalize({**payload, "source": "第1页"}, "暑期手册.pdf")[0]
            ids[name] = uuid.uuid4().hex
            conn.execute("INSERT INTO kb_drafts (draft_id, file_id, seq, payload, source, issues, status, created_at) "
                         "VALUES (?, ?, ?, ?, '第1页', '[]', 'pending', '2026-10-06')",
                         (ids[name], file_id, n, json.dumps(entity.model_dump(), ensure_ascii=False)))
    (root / "b1" / f"{file_id}.pdf.txt").write_text(SOURCE, "utf-8")
    return ids, file_id


def file_status(file_id: str) -> str:
    with st.connect() as conn:
        return conn.execute("SELECT status FROM kb_uploads WHERE file_id = ?", (file_id,)).fetchone()[0]


def put(client, draft_id, **changes):
    entity = client.get(f"/api/knowledge/drafts/{draft_id}", headers=H).json()["entity"]
    return client.put(f"/api/knowledge/drafts/{draft_id}", headers=H, json={**entity, **changes})


# ---------- 编辑与把关 ----------
def test_error_blocks_import_until_fixed(client, made):
    ids, _ = made
    r = client.post(f"/api/knowledge/drafts/{ids['money']}/import", headers=H, json={})
    assert r.status_code == 409 and "1680 元" in r.json()["detail"]                 # 保存时没审核也拦得住（入库时重新审核）
    fixed = put(client, ids["money"], body="价格以价格卡为准，可以咨询顾问。")
    assert fixed.status_code == 200 and fixed.json()["issues"] == []
    assert fixed.json()["entity"]["attrs"]["locator"] == "导入·暑期手册.pdf·第1页"      # 出处沿用原来的
    assert client.post(f"/api/knowledge/drafts/{ids['money']}/import", headers=H, json={}).status_code == 200


def test_edit_reaudits(client, made):
    ids, _ = made
    r = put(client, ids["leave"], body="请提前 8 小时请假，保证提高专注力。").json()
    rules = {i["rule"] for i in r["issues"]}
    assert {"promise", "unsupported"} <= rules                                       # 8 在原文里找不到


# ---------- 新建入库 ----------
def test_import_new_searchable_with_stable_code(client, made):
    ids, file_id = made
    r = client.post(f"/api/knowledge/drafts/{ids['leave']}/import", headers=H, json={})
    assert r.status_code == 200
    entity = r.json()["entity"]
    assert entity["code"] == ps.default_code(ids["leave"]) and entity["code"].startswith("IM-")
    assert entity["origin"] == "admin_new" and entity["is_active"]
    assert entity["attrs"]["importedFrom"] == {"file_id": file_id, "draft_id": ids["leave"]}
    assert r.json()["draft"]["status"] == "imported" and r.json()["draft"]["entity_id"] == entity["entity_id"]
    hit = st.search("暑期怎么请假", record_miss=False).hits[0]
    assert hit.entity_id == entity["entity_id"] and hit.citation.locator == "导入·暑期手册.pdf·第1页"
    again = client.post(f"/api/knowledge/drafts/{ids['leave']}/import", headers=H, json={})
    assert again.status_code == 409                                                  # 已入库的不能再入库
    assert put(client, ids["leave"], body="改").status_code == 409                    # 也不能再修改


def test_import_custom_code_and_inactive(client, made):
    ids, _ = made
    r = client.post(f"/api/knowledge/drafts/{ids['leave']}/import", headers=H, json={"code": "P-SUMMER", "active": False})
    entity = r.json()["entity"]
    assert entity["code"] == "P-SUMMER" and not entity["is_active"]
    assert not any(h.entity_id == entity["entity_id"] for h in st.search("暑期怎么请假", record_miss=False).hits)
    dup = client.post(f"/api/knowledge/drafts/{ids['invoice']}/import", headers=H, json={"code": "P-SUMMER"})
    assert dup.status_code == 409 and "已存在" in dup.json()["detail"]
    assert client.get(f"/api/knowledge/drafts/{ids['invoice']}", headers=H).json()["status"] == "pending"


def test_course_import_updates_catalog(client, made):
    ids, _ = made
    client.post(f"/api/knowledge/drafts/{ids['camp']}/import", headers=H, json={})
    names = [c["name"] for c in client.get("/api/catalog").json()["courses"]]
    assert "暑期训练营" in names


def test_import_hints_gaps_maybe_answered(client, made):
    ids, _ = made
    st.record_gap("能开发票吗？", 0.0)
    r = client.post(f"/api/knowledge/drafts/{ids['invoice']}/import", headers=H, json={}).json()
    assert any(m["query"] == "能开发票吗？" for m in r["also_answered"])


# ---------- 合并 ----------
def test_merge_questions_keeps_content_and_origin(client, made):
    ids, _ = made
    target = st.get_entity_by_code("P-ATT")
    r = client.post(f"/api/knowledge/drafts/{ids['leave']}/merge", headers=H,
                    json={"entity_id": target.entity_id, "mode": "questions"})
    assert r.status_code == 200
    after = st.get_entity_by_code("P-ATT")
    assert after.body == target.body and after.origin == "file"                     # 内容、来源都不变
    assert "暑期怎么请假" in after.admin_questions


def test_merge_replace_changes_content(client, made):
    ids, _ = made
    target = st.get_entity_by_code("P-ATT")
    r = client.post(f"/api/knowledge/drafts/{ids['leave']}/merge", headers=H,
                    json={"entity_id": target.entity_id, "mode": "replace"})
    after = r.json()["entity"]
    assert after["body"] == "请提前 6 小时请假。" and after["origin"] == "admin_edited"
    assert after["name"] == target.name and after["attrs"]["locator"] == target.attrs["locator"]   # 名称、出处保留
    assert after["attrs"]["mergedFrom"]["draft_id"] == ids["leave"] and "importedFrom" not in after["attrs"]
    assert "暑期怎么请假" in after["questions"] and set(target.questions) <= set(after["questions"])


def test_related_entities_flagged_and_returned(client, made):
    """实测问题：P-ATT 替换为 6 小时后，F12 仍写 4 小时。审核时提示相关资料，合并后也列出来提醒一起改。"""
    ids, _ = made
    issues = client.get(f"/api/knowledge/drafts/{ids['leave']}", headers=H).json()["issues"]
    assert issues == []                                                     # 夹具写的是空审核结果；重新审核一次
    issues = put(client, ids["leave"], body="集体课需至少提前 6 小时请假，可不计课时并安排补课。").json()["issues"]
    related = next(i for i in issues if i["rule"] == "related")
    assert "F12" in [r["code"] for r in related["items"]] and len(related["items"]) <= 3
    target = st.get_entity_by_code("P-ATT")
    r = client.post(f"/api/knowledge/drafts/{ids['leave']}/merge", headers=H,
                    json={"entity_id": target.entity_id, "mode": "replace"}).json()
    codes = [x["code"] for x in r["related"]]
    assert "F12" in codes and "P-ATT" not in codes                          # 不含自己


def test_unrelated_draft_has_no_related_hint(client, made):
    ids, _ = made
    issues = put(client, ids["invoice"], body="可以开普通发票。").json()["issues"]
    assert "related" not in [i["rule"] for i in issues]


def test_merge_replace_blocked_by_errors_but_questions_allowed(client, made):
    ids, _ = made
    target = st.get_entity_by_code("F01").entity_id
    r = client.post(f"/api/knowledge/drafts/{ids['money']}/merge", headers=H, json={"entity_id": target, "mode": "replace"})
    assert r.status_code == 409
    r = client.post(f"/api/knowledge/drafts/{ids['money']}/merge", headers=H, json={"entity_id": target, "mode": "questions"})
    assert r.status_code == 200                                                      # 只加问法时正文里的金额不进知识库
    assert "训练营多少钱？" in st.get_entity_by_code("F01").admin_questions             # 问答类连同名称一起加


def test_merge_missing_target(client, made):
    ids, _ = made
    r = client.post(f"/api/knowledge/drafts/{ids['leave']}/merge", headers=H, json={"entity_id": "nope", "mode": "questions"})
    assert r.status_code == 404


# ---------- 放弃与文件状态 ----------
def test_discard_restore_and_file_status(client, made):
    ids, file_id = made
    for name in ("money", "camp", "invoice"):
        assert client.post(f"/api/knowledge/drafts/{ids[name]}/discard", headers=H).json()["status"] == "discarded"
    assert file_status(file_id) == "parsed"                                          # 还有一条待处理
    client.post(f"/api/knowledge/drafts/{ids['leave']}/discard", headers=H)
    assert file_status(file_id) == "discarded"                                       # 全部放弃
    assert client.post(f"/api/knowledge/drafts/{ids['leave']}/restore", headers=H).json()["status"] == "pending"
    assert file_status(file_id) == "parsed"                                          # 撤销放弃后回到已解析
    client.post(f"/api/knowledge/drafts/{ids['leave']}/import", headers=H, json={})
    assert file_status(file_id) == "imported"                                        # 有入库的
    assert client.post(f"/api/knowledge/drafts/{ids['leave']}/restore", headers=H).status_code == 409
    assert client.post(f"/api/knowledge/uploads/{file_id}/parse", headers=H).status_code == 409   # 已入库的文件不能重新解析


def test_drafts_need_key(client, made):
    ids, _ = made
    assert client.get(f"/api/knowledge/drafts/{ids['leave']}").status_code == 401
    assert client.get("/api/knowledge/drafts/nope", headers=H).status_code == 404
