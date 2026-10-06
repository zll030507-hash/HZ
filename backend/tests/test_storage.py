"""知识库存储（SQLite）：建库与升级、演示数据与澄星知识库导入、增删改查、检索与盲区、会话记录。
每个测试使用独立的临时库，不联网。"""
import json
import re
import sqlite3

import pytest
from pydantic import ValidationError

from app.schemas.knowledge import EntityIn, EntityPatch
from app.services import kb_import
from app.services import storage_service as st

KB = json.loads((st.DEMO_DIR / "knowledge-base.json").read_text(encoding="utf-8"))


@pytest.fixture(autouse=True)
def fresh_db(tmp_path, monkeypatch):
    monkeypatch.setenv("EDU_DB_PATH", str(tmp_path / "kb.db"))
    st.init_db()


def _course(**kw) -> EntityIn:
    base = dict(category="course", name="篮球启蒙课", title="球感与团队协作", tags=["小班", "游戏化"],
                target_ages="6～9 岁", pedagogy_highlight="运球游戏培养球感\n分组对抗练习团队协作",
                trial_price_fen=990, original_price_fen=19800)
    return EntityIn(**{**base, **kw})


def test_wal_and_tables():
    with st.connect() as conn:
        assert conn.execute("PRAGMA journal_mode").fetchone()[0] == "wal"
        tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
    assert {"entities", "chunks", "chat_history", "unanswered_queries"} <= tables


def test_seed_is_idempotent():
    assert st.seed_demo() == 0                            # 已有数据时不重复导入
    assert st.list_entities()[1] == len(kb_import.build_entities(KB))


def test_prices_are_integer_fen():
    plan = st.get_entity_by_code("C03").attrs["pricing"]
    assert isinstance(plan["unitPriceFen"], int)
    assert all(isinstance(p["priceFen"], int) for p in plan["packages"])


def test_create_update_list_delete():
    before = st.list_entities(category="course")[1]
    e = st.create_entity(_course())
    assert len(e.entity_id) == 32 and e.is_active
    updated = st.update_entity(e.entity_id, EntityPatch(trial_price_fen=1990))
    assert updated.trial_price_fen == 1990 and updated.name == "篮球启蒙课"
    items, total = st.list_entities(category="course", limit=1, offset=0)
    assert total == before + 1 and len(items) == 1
    assert st.delete_entity(e.entity_id)                  # 软下架
    assert not st.get_entity(e.entity_id).is_active
    assert st.list_entities(category="course", is_active=True)[1] == before
    assert st.delete_entity(e.entity_id, hard=True)       # 物理删除，切片一起删除
    assert st.get_entity(e.entity_id) is None
    with st.connect() as conn:
        assert conn.execute("SELECT COUNT(*) FROM chunks WHERE entity_id = ?", (e.entity_id,)).fetchone()[0] == 0
    assert st.update_entity("missing", EntityPatch(name="x")) is None
    assert not st.delete_entity("missing")


def test_patch_rejects_null_for_required_field():
    e = st.create_entity(_course())
    with pytest.raises(ValueError):
        st.update_entity(e.entity_id, EntityPatch(name=None))


def test_input_validation():
    with pytest.raises(ValidationError):
        _course(trial_price_fen=-1)
    with pytest.raises(ValidationError):
        _course(file_path="../secret.txt")
    with pytest.raises(ValidationError):
        EntityIn(category="course", name="x", entity_id="由外部指定")   # entity_id 只能由系统生成
    assert _course(file_path="posters/a.png").file_path == "posters/a.png"


def test_chunks_never_contain_prices():
    e = st.create_entity(_course())
    with st.connect() as conn:
        texts = [r[0] for r in conn.execute("SELECT text FROM chunks WHERE entity_id = ?", (e.entity_id,))]
    assert texts and not any(word in t for t in texts for word in ("990", "9.9", "19800", "198", "元", "¥", "￥"))


def test_search_returns_parent_context_and_citation():
    e = st.create_entity(_course())
    result = st.search("运球游戏培养球感", record_miss=False)
    hit = result.hits[0]
    assert hit.entity_id == e.entity_id and hit.score >= st.MISS_THRESHOLD and not result.missed
    assert hit.citation.source_file == "entities" and hit.citation.locator == "基本资料"
    assert hit.matched_text in hit.context


def test_summary_rebuilt_on_update():
    e = st.create_entity(_course())
    st.update_entity(e.entity_id, EntityPatch(pedagogy_highlight="投篮姿势纠正"))
    assert st.search("投篮姿势", record_miss=False).hits[0].entity_id == e.entity_id
    assert st.search("运球游戏", record_miss=False).best_score < 1


def test_inactive_and_internal_are_hidden_from_parents():
    hidden = st.create_entity(_course(name="内部教研手册", visibility="internal", pedagogy_highlight="内部排课原则"))
    assert all(h.entity_id != hidden.entity_id for h in st.search("内部排课原则", record_miss=False).hits)
    assert st.search("内部排课原则", audience="staff", record_miss=False).hits[0].entity_id == hidden.entity_id
    sold = st.create_entity(_course())
    st.delete_entity(sold.entity_id)
    assert all(h.entity_id != sold.entity_id for h in st.search("篮球启蒙课", record_miss=False).hits)


def test_long_document_parent_child_chunks():
    e = st.create_entity(_course())
    text = "。".join(f"第{i}条教研要点说明运球节奏与专注力的关系" for i in range(60)) + "。"
    parents = st.add_document(e.entity_id, "docs/教研手册.pdf", [("第 3 页", text)])
    assert parents >= 2
    with st.connect() as conn:
        rows = conn.execute("SELECT kind, LENGTH(text) AS n FROM chunks WHERE source_file = 'docs/教研手册.pdf'").fetchall()
    assert max(r["n"] for r in rows if r["kind"] == "parent") <= st.PARENT_SIZE
    assert max(r["n"] for r in rows if r["kind"] == "child") <= st.CHILD_SIZE
    hit = st.search("第59条教研要点", audience="staff", record_miss=False).hits[0]
    assert hit.citation.source_file == "docs/教研手册.pdf" and hit.citation.locator == "第 3 页"
    assert hit.matched_text in hit.context
    with st.connect() as conn:
        most = conn.execute("SELECT MAX(n) FROM (SELECT COUNT(*) AS n FROM chunks WHERE kind = 'child' "
                            "AND source_file = 'docs/教研手册.pdf' GROUP BY parent_id)").fetchone()[0]
    assert most > 1                                       # 一个父切片对应多个子切片
    with pytest.raises(KeyError):
        st.add_document("missing", "x.pdf", [("第 1 页", "内容")])


def test_low_score_query_recorded_as_gap_and_deduplicated():
    for q in ["暑假集训包不包午饭？", "暑假集训包不包午饭", "暑假 集训包不包午饭!"]:
        assert st.search(q).missed
    gaps = st.list_gaps()
    assert len(gaps) == 1 and gaps[0].count == 3
    assert st.resolve_gap(gaps[0].id) and st.list_gaps() == []
    assert st.search("暑假集训包不包午饭").missed and st.list_gaps()[0].count == 4   # 再次出现时重新打开


def test_gap_query_is_masked():
    st.search("我的电话是 13812345678 有没有早上的班")
    assert "13812345678" not in st.list_gaps()[0].query


def test_chat_history_masks_and_rejects_full_phone():
    st.record_chat("s1", "parent", "我手机 13812345678，孩子 7 岁", phone_masked="138****5678", bant_score=60)
    rows = st.chat_of("s1")
    assert rows[0]["text"] == "我手机 138****5678，孩子 7 岁" and rows[0]["phone_masked"] == "138****5678"
    with pytest.raises(ValueError):
        st.record_chat("s1", "parent", "hi", phone_masked="13812345678")
    with pytest.raises(sqlite3.IntegrityError):
        st.record_chat("s1", "hacker", "hi")


def test_chat_history_not_searchable():
    st.record_chat("s1", "parent", "孩子叫小明，住在幸福小区")
    assert st.search("幸福小区", audience="staff", record_miss=False).hits == []


def test_update_rolls_back_when_chunk_rebuild_fails(monkeypatch):
    e = st.create_entity(_course())

    def boom(*_):
        raise RuntimeError("切片重建失败")
    monkeypatch.setattr(st, "_rebuild_summary", boom)
    with pytest.raises(RuntimeError):
        st.update_entity(e.entity_id, EntityPatch(name="新名字", trial_price_fen=1))
    after = st.get_entity(e.entity_id)
    assert after.name == "篮球启蒙课" and after.trial_price_fen == 990     # 整体回滚


# ---------- 澄星知识库 ----------
def test_kb_import_visibility():
    items, total = st.list_entities(limit=100)
    assert total == len(KB["teachers"]) + len(KB["courses"]) + len(KB["faqs"]) + len(KB["institution"]["campuses"]) + 5
    internal = {e.code for e in items if e.visibility == "internal"}
    assert internal == {"PRICING", "F10"}                 # F10 的答案提到"接口"，不给家长看
    assert st.get_entity_by_code("F10").body == KB["faqs"][9]["answer"]     # 原文保留


def test_kb_internal_specs_not_imported():
    with st.connect() as conn:
        texts = " ".join(r[0] for r in conn.execute("SELECT text FROM chunks"))
    for word in ("/api/", "course_session", "search_available_slots", "response_templates", "{campus}"):
        assert word not in texts


def test_no_amount_in_any_chunk_except_trial_price():
    with st.connect() as conn:
        texts = [r[0] for r in conn.execute("SELECT text FROM chunks")]
    amounts = {m for t in texts for m in re.findall(r"[\d,.]+\s*元", t)}
    assert amounts == {"9.9 元"}                          # 只有 9.9 元体验课；其余金额只在 attrs 中，由代码计算


def test_kb_prices_parsed_to_fen():
    c03 = st.get_entity_by_code("C03").attrs["pricing"]
    assert c03["unitPriceFen"] == 23800
    assert {"sessions": 24, "priceFen": 498000} in c03["packages"]
    c08 = st.get_entity_by_code("C08").attrs["pricing"]["private"]
    assert c08[0] == {"minutes": 60, "unitPriceFen": 39800, "cardSessions": 10, "cardPriceFen": 368000}
    assert "pricing" not in st.get_entity_by_code("C09").attrs            # 家长课堂没有价格方案


@pytest.mark.parametrize("query, code", [
    ("能不能先试一节", "F04"),
    ("星河校区在哪", "CAMPUS-2"),
    ("韩教练教什么", "T007"),
    ("不想上了能退钱吗", "P-REF|F20"),        # 退费规则和"可以退款吗"问答同分，都是正确答案
    ("家长能旁听吗", "F11"),
    ("请假怎么算", "P-ATT"),
])
def test_colloquial_queries_hit(query, code):
    r = st.search(query, record_miss=False)
    assert not r.missed and r.hits[0].entity_id in {st.get_entity_by_code(c).entity_id for c in code.split("|")}
    assert r.hits[0].citation.source_file == kb_import.KB_FILE


def test_category_filter():
    assert all(h.category == "coach" for h in st.search("星河校区在哪", categories=("coach",), record_miss=False).hits)
    r = st.search("星河校区在哪", categories=st.CATEGORIES_BY_INTENT["location"], record_miss=False)
    assert r.hits[0].category == "campus"


def test_internal_kb_answer_hidden_from_parents():
    f10 = st.get_entity_by_code("F10").entity_id
    assert all(h.entity_id != f10 for h in st.search("上课时间如何安排", record_miss=False).hits)
    assert st.search("上课时间如何安排", audience="staff", record_miss=False).hits[0].entity_id == f10


def test_no_answer_in_kb_is_a_gap():
    for q in ("有停车位吗", "暑假集训包不包午饭"):
        assert st.search(q).missed
    assert {g.query for g in st.list_gaps()} == {"有停车位吗", "暑假集训包不包午饭"}


def _legacy_db(version: int) -> None:
    """造一个旧版本的库，里面只有 courses.json 时代的两条演示数据（林老师和旧课程）及其切片。"""
    schema = st.SCHEMA
    if version == 1:                                      # v1 没有 code / body / questions
        for line in ("    code               TEXT,\n", "    body               TEXT NOT NULL DEFAULT '',\n",
                     "    questions          TEXT NOT NULL DEFAULT '[]',\n"):
            assert line in schema
            schema = schema.replace(line, "")
    with st.connect() as conn:
        conn.executescript(schema)
        for eid, category, name, code in (("a" * 32, "coach", "林老师", "DEMO-COACH"),
                                          ("b" * 32, "course", "专注力体能成长课", "DEMO-COURSE")):
            if version == 1:
                conn.execute("INSERT INTO entities (entity_id, category, name, created_at, updated_at) "
                             "VALUES (?, ?, ?, '2026-10-06T00:00:00', '2026-10-06T00:00:00')", (eid, category, name))
            else:
                conn.execute("INSERT INTO entities (entity_id, category, code, name, visibility, created_at, updated_at) "
                             "VALUES (?, ?, ?, ?, 'internal', '2026-10-06T00:00:00', '2026-10-06T00:00:00')",
                             (eid, category, code, name))
            conn.execute("INSERT INTO chunks VALUES (?, ?, 'parent', NULL, 'x', 'entities', '基本资料')", (f"{eid}#s", eid))
            conn.execute("INSERT INTO chunks VALUES (?, ?, 'child', ?, 'x', 'entities', '基本资料')",
                         (f"{eid}#s.c0", eid, f"{eid}#s"))
        conn.execute(f"PRAGMA user_version = {version}")


@pytest.mark.parametrize("version", [1, 2])
def test_upgrade_removes_legacy_demo(tmp_path, monkeypatch, version):
    """旧版本升级到 3：courses.json 时代的林老师和旧课程连同切片一起删除，只剩澄星知识库。"""
    monkeypatch.setenv("EDU_DB_PATH", str(tmp_path / f"v{version}.db"))
    _legacy_db(version)
    st.init_db()
    assert st.list_entities()[1] == len(kb_import.build_entities(KB))
    assert st.get_entity("a" * 32) is None and st.get_entity("b" * 32) is None
    with st.connect() as conn:
        assert conn.execute("PRAGMA user_version").fetchone()[0] == st.SCHEMA_VERSION
        assert not conn.execute("SELECT 1 FROM chunks WHERE entity_id IN (?, ?)", ("a" * 32, "b" * 32)).fetchone()


def test_ties_are_ordered_by_code(tmp_path, monkeypatch):
    """同分时按业务编号排序：两次独立建库（entity_id 随机不同），结果必须一致。"""
    def ranked(name):
        monkeypatch.setenv("EDU_DB_PATH", str(tmp_path / name))
        st.init_db()
        code_of = {e.entity_id: e.code for e in st.list_entities(limit=100)[0]}
        return [code_of[h.entity_id] for h in st.search("老师是专业的吗", k=3, record_miss=False).hits]
    first, second = ranked("a.db"), ranked("b.db")
    assert first == second == sorted(first)                # 多位老师的"×老师"同分，按编号从小到大



# ---------- 方式一：常见词降权、触发词、扩大分流、演示数据按指纹同步 ----------
def _code(result):
    return st.get_entity(result.hits[0].entity_id).code if result.hits else None


def test_common_words_weigh_less():
    """"老师"出现在很多条资料里，权重低；名字、专长等少见的词决定排名。"""
    assert _code(st.search("张晓峰老师带哪个年龄段的", record_miss=False)) == "T001"
    assert _code(st.search("想练爆发力找哪个教练", record_miss=False)) in {"T005", "C05"}


def test_triggers_are_imported_and_matched():
    assert "转课" in st.get_entity_by_code("F07").questions
    r = st.search("转课到跳绳班行不行", record_miss=False)
    assert _code(r) == "F07" and not r.missed


def test_wider_intent_mapping():
    """意图判为价格的知识类提问，也能在问答 / 政策里查到（检索切片里没有金额）。"""
    r = st.search("买 48 次的有效期多长", categories=st.CATEGORIES_BY_INTENT["price"], record_miss=False)
    assert _code(r) == "P-VAL"
    assert {"pain", "schedule", "price"} <= set(st.CATEGORIES_BY_INTENT)


def test_unknown_trigger_code_rejected():
    with pytest.raises(ValueError):
        kb_import.build_entities(KB, {"F99": ["随便"]})


@pytest.fixture()
def demo_copy(tmp_path, monkeypatch):
    """把演示数据文件复制到临时目录，测试里可以随意修改。"""
    files = []
    for src in st.DEMO_FILES:
        dst = tmp_path / src.name
        dst.write_bytes(src.read_bytes())
        files.append(dst)
    monkeypatch.setattr(st, "DEMO_FILES", tuple(files))
    return files


def test_sync_skips_when_unchanged(demo_copy):
    st.seed_demo()                                         # 文件路径变了但内容相同，指纹相同
    assert st.seed_demo() == 0


def test_sync_reimports_when_file_changes(demo_copy):
    st.seed_demo()
    manual = st.create_entity(_course())                   # 手工新增的资料
    st.record_chat("s1", "parent", "你好")
    st.record_gap("有停车位吗", 0.1)
    old_f07 = st.get_entity_by_code("F07").entity_id

    triggers = json.loads(demo_copy[1].read_text(encoding="utf-8"))
    triggers["triggers"]["F07"].append("调班")
    demo_copy[1].write_text(json.dumps(triggers, ensure_ascii=False), encoding="utf-8")
    assert st.seed_demo() == len(kb_import.build_entities(KB))      # 指纹变了：整体重新导入

    f07 = st.get_entity_by_code("F07")
    assert "调班" in f07.questions and f07.entity_id == old_f07     # 新触发词生效；按编号逐条更新，内部 ID 不变
    assert _code(st.search("想调班", record_miss=False)) == "F07"
    assert st.get_entity(manual.entity_id) is not None              # 手工新增的资料不受影响
    assert st.chat_of("s1") and st.list_gaps()                      # 会话记录、盲区问题不受影响
    assert st.list_entities(limit=100)[1] == len(kb_import.build_entities(KB)) + 1   # 没有重复导入
    assert st.seed_demo() == 0


def test_sync_rolls_back_on_error(demo_copy):
    st.seed_demo()
    before = st.demo_fingerprint()
    old_f07 = st.get_entity_by_code("F07").entity_id
    demo_copy[1].write_text(json.dumps({"triggers": {"F99": ["不存在"]}}, ensure_ascii=False), encoding="utf-8")
    with pytest.raises(ValueError):
        st.seed_demo()
    assert st.get_entity_by_code("F07").entity_id == old_f07       # 原有资料保持不变
    with st.connect() as conn:
        assert conn.execute("SELECT fingerprint FROM demo_sync").fetchone()[0] == before


# ---------- 会话记录的保存期限 ----------
from datetime import datetime, timedelta  # noqa: E402

T0 = datetime(2026, 10, 6, 12, 0, 0)


@pytest.mark.parametrize("flags, grade, tier, days", [
    ({}, "C", "other", 7),
    ({}, "B", "other", 7),
    ({}, "A", "high", 14),
    ({"phone_left": True}, "B", "followup", 30),
    ({"booked": True}, "A", "followup", 30),
    ({"needs_human": True}, "C", "human", 30),                 # 投诉等对话分数可能很低，也要保留
])
def test_retention_tier(flags, grade, tier, days):
    sid = f"T-{tier}-{grade}-{len(flags)}"
    assert st.update_session(sid, score=50, grade=grade, now=T0, **flags) == tier
    s = st.session_summary(sid)
    assert s["retain_until"] == (T0 + timedelta(days=days)).isoformat(timespec="seconds")


def test_retention_only_goes_up():
    sid = "T-up"
    st.update_session(sid, score=85, grade="A", phone_left=True, now=T0)               # 留资：30 天
    st.update_session(sid, score=40, grade="C", now=T0 + timedelta(hours=1))           # 后面分数变低
    s = st.session_summary(sid)
    assert s["tier"] == "followup" and s["phone_left"] == 1 and s["max_grade"] == "A" and s["max_score"] == 85
    assert s["turns"] == 2
    assert s["retain_until"] == (T0 + timedelta(hours=1, days=30)).isoformat(timespec="seconds")   # 从最后一次对话起算


def test_purge_deletes_text_keeps_summary():
    st.record_chat("T-old", "parent", "孩子在实验小学二年级，上课坐不住")
    st.update_session("T-old", score=40, grade="C", now=T0)                            # 7 天
    st.record_chat("T-keep", "parent", "想约体验课")
    st.update_session("T-keep", score=90, grade="A", booked=True, now=T0)              # 30 天
    removed = st.purge_expired(now=T0 + timedelta(days=8))
    assert removed["sessions"] >= 1 and removed["messages"] >= 1
    assert st.chat_of("T-old") == [] and st.chat_of("T-keep")                          # 到期的原话删除，未到期的保留
    summary = st.session_summary("T-old")
    assert summary["purged_at"] and summary["max_grade"] == "C" and summary["turns"] == 1   # 数字摘要保留
    assert st.purge_expired(now=T0 + timedelta(days=8))["sessions"] == 0               # 不重复清理


def test_purge_orphans_and_resolved_gaps():
    with st.connect() as conn:                                                          # 没有会话摘要的旧记录
        conn.execute("INSERT INTO chat_history (session_id, role, text, created_at) VALUES ('T-orphan', 'parent', 'x', ?)",
                     ((T0 - timedelta(days=10)).isoformat(timespec="seconds"),))
    st.record_gap("旧问题已经解决了吗", 0.1)
    gap = next(g for g in st.list_gaps(limit=100) if g.query == "旧问题已经解决了吗")
    st.resolve_gap(gap.id)
    with st.connect() as conn:
        conn.execute("UPDATE unanswered_queries SET last_seen = ? WHERE id = ?",
                     ((T0 - timedelta(days=31)).isoformat(timespec="seconds"), gap.id))
    removed = st.purge_expired(now=T0)
    assert st.chat_of("T-orphan") == [] and removed["resolved_gaps"] >= 1
    assert all(g.query != "旧问题已经解决了吗" for g in st.list_gaps(status=None, limit=100))


def test_clear_chats_keeps_summaries():
    st.record_chat("T-clear", "parent", "你好")
    st.update_session("T-clear", score=40, grade="C", now=T0)
    assert st.clear_chats() >= 1
    assert st.chat_of("T-clear") == [] and st.session_summary("T-clear")["purged_at"]


# ---------- 阶段 1：资料来源、按编号同步、编号登记、恢复、换版检查 ----------
from app.services import kb_check  # noqa: E402
from app.schemas.knowledge import EntityPatch as Patch  # noqa: E402


def _edit_json(path, change):
    data = json.loads(path.read_text(encoding="utf-8"))
    change(data)
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")


def test_sync_keeps_admin_content_but_merges_file_triggers(demo_copy):
    st.seed_demo()
    c03 = st.get_entity_by_code("C03")
    st.update_entity(c03.entity_id, Patch(title="后台改过的课程目标"), by_admin=True)
    _edit_json(demo_copy[0], lambda kb: next(c for c in kb["courses"] if c["code"] == "C03").update(goal="文件里的新目标"))
    _edit_json(demo_copy[1], lambda t: t["triggers"].setdefault("C03", []).append("专注课"))
    st.seed_demo()
    after = st.get_entity_by_code("C03")
    assert after.origin == "admin_edited" and after.title == "后台改过的课程目标"     # 内容以后台为准
    assert "专注课" in after.questions and after.entity_id == c03.entity_id             # 文件触发词照样合并


def test_sync_updates_file_entities_and_deletes_removed(demo_copy):
    st.seed_demo()
    st.update_entity(st.get_entity_by_code("F20").entity_id, Patch(body="后台改过"), by_admin=True)
    _edit_json(demo_copy[0], lambda kb: kb.update(faqs=[f for f in kb["faqs"]
                                                       if f["question"] not in ("可以退款吗？", "退款多久到账？")]))
    _edit_json(demo_copy[0], lambda kb: next(t for t in kb["teachers"] if t["id"] == "T001").update(years="13 年"))
    _edit_json(demo_copy[1], lambda t: t["triggers"].pop("F21"))                       # 触发词也要同步删（否则导入失败）
    st.seed_demo()
    assert st.get_entity_by_code("F21") is None                                         # 来自文件、文件里删了 → 删除
    assert st.get_entity_by_code("F20").body == "后台改过"                               # 后台改过 → 保留
    assert "13 年" in st.get_entity_by_code("T001").body                                 # 来自文件 → 按文件更新


def test_code_registry_prevents_shift(demo_copy):
    st.seed_demo()
    _edit_json(demo_copy[0], lambda kb: kb["faqs"].reverse())                           # 新版调换了问答顺序
    st.seed_demo()
    assert st.get_entity_by_code("F07").name == "是否支持更换课程？"                     # 编号仍指向同一条问答
    assert st.search("转课到跳绳班行不行", record_miss=False).hits[0].code == "F07"


def test_unregistered_faq_gets_stable_code(demo_copy):
    _edit_json(demo_copy[0], lambda kb: kb["faqs"].append(
        {"category": "价格与服务", "question": "能开发票吗？", "answer": "可以开具普通发票。"}))
    st.seed_demo()
    code = next(e.code for e in st.list_entities(category="faq", limit=100)[0] if e.name == "能开发票吗？")
    assert kb_import.UNREGISTERED.match(code)
    assert code == next(e.code for e in st.demo_entities() if e.name == "能开发票吗？")    # 按原文生成，每次相同


def test_admin_new_code_conflict_skips_file_item(demo_copy):
    st.seed_demo()
    st.create_entity(EntityIn(category="faq", code="F99", name="后台写的问答", body="后台答案"))
    _edit_json(demo_copy[2], lambda c: c["faqs"].update({"能开发票吗？": "F99"}))
    _edit_json(demo_copy[0], lambda kb: kb["faqs"].append(
        {"category": "价格与服务", "question": "能开发票吗？", "answer": "文件答案"}))
    st.seed_demo()
    assert st.get_entity_by_code("F99").body == "后台答案"


def test_reset_demo(demo_copy):
    st.seed_demo()
    c03 = st.get_entity_by_code("C03")
    st.update_entity(c03.entity_id, Patch(title="后台改过", admin_questions=["临时词"], is_active=False), by_admin=True)
    new = st.create_entity(EntityIn(category="faq", code="F-NEW", name="后台问答", body="答案"))
    assert st.reset_demo() == {"restored": 1, "dropped": 0}
    back = st.get_entity_by_code("C03")
    assert back.origin == "file" and back.title != "后台改过" and back.is_active and "临时词" not in back.questions
    assert st.get_entity(new.entity_id) is not None
    assert st.reset_demo(drop_admin_new=True)["dropped"] == 1 and st.get_entity(new.entity_id) is None


def test_upgrade_v5_to_v6(tmp_path, monkeypatch):
    monkeypatch.setenv("EDU_DB_PATH", str(tmp_path / "v5.db"))
    schema = st.SCHEMA
    for line in ("    origin             TEXT NOT NULL DEFAULT 'file' CHECK (origin IN ('file', 'admin_edited', 'admin_new')),\n",
                 "    file_questions     TEXT NOT NULL DEFAULT '[]',\n", "    admin_questions    TEXT NOT NULL DEFAULT '[]'\n"):
        assert line in schema
        schema = schema.replace(line, "")
    schema = schema.replace("    updated_at         TEXT NOT NULL,\n);", "    updated_at         TEXT NOT NULL\n);")
    with st.connect() as conn:
        conn.executescript(schema)
        conn.execute("INSERT INTO entities (entity_id, category, code, name, questions, file_path, created_at, updated_at) "
                     "VALUES ('m1', 'faq', 'F-MANUAL', '手工问答', '[\"手工\"]', NULL, '2026-10-06', '2026-10-06')")
        conn.execute("PRAGMA user_version = 5")
    st.init_db()
    manual = st.get_entity("m1")
    assert manual.origin == "admin_new" and manual.admin_questions == ["手工"]
    assert st.get_entity_by_code("F07").origin == "file"
    with st.connect() as conn:
        assert conn.execute("PRAGMA user_version").fetchone()[0] == st.SCHEMA_VERSION == 9
        assert conn.execute("SELECT COUNT(*) FROM kb_uploads").fetchone()[0] == 0          # 版本 7：上传文件表


def test_kb_check_reports(demo_copy):
    st.seed_demo()
    assert kb_check.check(*demo_copy)["ok"] and not kb_check.check(*demo_copy)["warnings"]
    st.update_entity(st.get_entity_by_code("F21").entity_id, Patch(body="后台改过"), by_admin=True)

    def change(kb):
        kb["teachers"] = [t for t in kb["teachers"] if t["id"] != "T002"]                 # 方案卡老师没了
        next(t for t in kb["teachers"] if t["id"] == "T009").update(name="王某某")       # 同编号换了人
        kb["faqs"] = [f for f in kb["faqs"] if f["question"] != "退款多久到账？"]         # 后台改过的被删
        kb["faqs"].append({"category": "价格与服务", "question": "能开发票吗？", "answer": "可以。"})
    _edit_json(demo_copy[0], change)
    _edit_json(demo_copy[1], lambda t: t["triggers"].setdefault("T002", ["林老师专注"]))
    r = kb_check.check(*demo_copy)
    text = json.dumps(r, ensure_ascii=False)
    assert not r["ok"] and "T002" in r["errors"][0]                                      # 触发词引用了不存在的编号
    for expected in ("罗知远 → 王某某", "能开发票吗？", "方案卡配置的老师 T002", "F21"):
        assert expected in text
    assert r["summary"]["removed"]["keep"] == ["F21"] and "T002" in r["summary"]["removed"]["delete"]
