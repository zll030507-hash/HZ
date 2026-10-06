"""资料导入第三步（阶段 6）：人工确认入库。不调用模型。说明见 docs/admin-api.md。

- 编辑草稿：保存时重新审核（代码规则，与阶段 5 相同）
- 新建入库：生成"后台新增"资料，编号默认 IM- + 草稿编号生成的 6 位（同一条草稿每次相同），可改；可选先不上架
- 合并到已有资料：只加问法（草稿问法加为后台触发词，不算修改内容）/ 用草稿替换内容（来源变为"后台改过"）
- 放弃 / 撤销放弃
- 还有"必须处理"的问题时不能入库（只加问法时只看问法里的金额）；"提醒"不拦
- 一个文件的草稿全部处理完：有入库的标"已入库"，全部放弃的标"已放弃"；撤销放弃时改回"已解析"
"""
import json
import sqlite3

from ..schemas.knowledge import Entity, EntityIn
from . import kb_rules
from . import parse_service as ps
from . import storage_service as st
from .storage_service import Conflict

CONTENT_FIELDS = ("title", "tags", "target_ages", "pedagogy_highlight", "body")   # "用草稿替换内容"时替换的字段
DRAFT_ONLY_ATTRS = ("locator", "importedFrom")                                    # 替换内容时不带到目标资料的 attrs


def _row(conn: sqlite3.Connection, draft_id: str) -> sqlite3.Row:
    row = conn.execute("SELECT * FROM kb_drafts WHERE draft_id = ?", (draft_id,)).fetchone()
    if row is None:
        raise LookupError("草稿不存在")
    return row


def _pending(conn: sqlite3.Connection, draft_id: str) -> sqlite3.Row:
    row = _row(conn, draft_id)
    if row["status"] != "pending":
        raise Conflict("这条草稿已经入库或放弃" + ("，如需重新处理请先撤销放弃" if row["status"] == "discarded" else ""))
    return row


def _source_text(file_id: str) -> str:
    with st.connect() as conn:
        upload = conn.execute("SELECT * FROM kb_uploads WHERE file_id = ?", (file_id,)).fetchone()
    path = ps.text_path(upload) if upload else None
    return path.read_text("utf-8") if path and path.exists() else ""


def _entity(row: sqlite3.Row) -> EntityIn:
    return EntityIn(**json.loads(row["payload"]))


def blocking(issues: list[dict]) -> list[str]:
    return [i["message"] for i in issues if i["level"] == "error"]


def get(draft_id: str) -> dict:
    with st.connect() as conn:
        return ps.draft_dict(_row(conn, draft_id))


def update(draft_id: str, item: EntityIn) -> dict:
    """修改草稿并重新审核。编号在入库时再定；出处（attrs.locator）沿用原来的。"""
    with st.connect() as conn:
        row = _pending(conn, draft_id)
        old = json.loads(row["payload"])
    attrs = {**item.attrs, "locator": old.get("attrs", {}).get("locator", "")}
    entity = item.model_copy(update={"code": None, "attrs": attrs})
    issues = ps.audit(entity, _source_text(row["file_id"]))
    with st.connect() as conn:
        _pending(conn, draft_id)
        conn.execute("UPDATE kb_drafts SET payload = ?, issues = ? WHERE draft_id = ?",
                     (json.dumps(entity.model_dump(), ensure_ascii=False), json.dumps(issues, ensure_ascii=False), draft_id))
        return ps.draft_dict(_row(conn, draft_id))


def _refresh_file(conn: sqlite3.Connection, file_id: str) -> None:
    counts = dict(conn.execute("SELECT status, COUNT(*) FROM kb_drafts WHERE file_id = ? GROUP BY status",
                               (file_id,)).fetchall())
    if counts.get("pending"):
        status = "parsed"
    elif counts.get("imported"):
        status = "imported"
    elif counts.get("discarded"):
        status = "discarded"
    else:
        return
    conn.execute("UPDATE kb_uploads SET status = ? WHERE file_id = ? AND status IN ('parsed', 'imported', 'discarded')",
                 (status, file_id))


def _mark(conn: sqlite3.Connection, row: sqlite3.Row, status: str, entity_id: str | None) -> None:
    conn.execute("UPDATE kb_drafts SET status = ?, entity_id = ? WHERE draft_id = ?", (status, entity_id, row["draft_id"]))
    _refresh_file(conn, row["file_id"])


def related_after(entity_id: str) -> list[dict]:
    """入库 / 合并之后，与这条资料内容相关的其他资料（提示一起检查，说法要一致）。"""
    entity = st.get_entity(entity_id)
    return ps.related_entities(entity, {entity_id}) if entity else []


def import_new(draft_id: str, code: str | None, active: bool) -> Entity:
    """新建入库。审核在读出草稿后重新做一次（不信任保存时的结果），有必须处理的问题就拒绝。"""
    with st.connect() as conn:
        row = _pending(conn, draft_id)
    entity = _entity(row)
    problems = blocking(ps.audit(entity, _source_text(row["file_id"])))
    if problems:
        raise Conflict("还有必须处理的问题，不能入库：" + "；".join(problems))
    code = (code or "").strip() or ps.default_code(draft_id)
    item = entity.model_copy(update={"code": code, "attrs": {
        **entity.attrs, "importedFrom": {"file_id": row["file_id"], "draft_id": draft_id}}})
    try:
        with st.connect() as conn:
            _pending(conn, draft_id)                          # 两次请求同时入库时只有一次成功
            entity_id = st._insert_entity(conn, item, origin="admin_new")
            if not active:
                conn.execute("UPDATE entities SET is_active = 0 WHERE entity_id = ?", (entity_id,))
            _mark(conn, row, "imported", entity_id)
    except sqlite3.IntegrityError:
        raise Conflict(f"编号 {code} 已存在，请换一个") from None
    return st.get_entity(entity_id)


def merge(draft_id: str, target_id: str, mode: str) -> Entity:
    """合并到已有资料。questions：草稿的问法（问答类连同名称）加为目标的后台触发词，内容和来源不变；
    replace：目标的标题、标签、适龄、风格、正文换成草稿的，价格等 attrs 用草稿的覆盖（出处不变），问法合并，来源变为"后台改过"。"""
    with st.connect() as conn:
        row = _pending(conn, draft_id)
    entity = _entity(row)
    if mode == "replace":
        problems = blocking(ps.audit(entity, _source_text(row["file_id"])))
    else:
        problems = [f"问法里写了金额（{a} 元）" for a in kb_rules.amounts_in_text({"questions": entity.questions})]
    if problems:
        raise Conflict("还有必须处理的问题，不能合并：" + "；".join(problems))
    new_questions = ([entity.name] if entity.category == "faq" else []) + entity.questions
    with st.connect() as conn:
        _pending(conn, draft_id)
        target = conn.execute("SELECT * FROM entities WHERE entity_id = ?", (target_id,)).fetchone()
        if target is None:
            raise LookupError("要合并到的资料不存在")
        admin_questions = st._merge(json.loads(target["admin_questions"]), new_questions)
        if len(st._merge(json.loads(target["file_questions"]), admin_questions)) > st.MAX_QUESTIONS:
            raise Conflict(f"合并后问法超过 {st.MAX_QUESTIONS} 条，请先在草稿里删掉一些问法")
        changes = {"admin_questions": admin_questions}
        if mode == "replace":
            changes.update({k: getattr(entity, k) for k in CONTENT_FIELDS})
            draft_attrs = {k: v for k, v in entity.attrs.items() if k not in DRAFT_ONLY_ATTRS}
            changes["attrs"] = {**json.loads(target["attrs"]), **draft_attrs,
                                "mergedFrom": {"file_id": row["file_id"], "draft_id": draft_id}}
        st._update_entity(conn, target_id, changes, by_admin=True)
        _mark(conn, row, "imported", target_id)
    return st.get_entity(target_id)


def discard(draft_id: str) -> dict:
    with st.connect() as conn:
        row = _pending(conn, draft_id)
        _mark(conn, row, "discarded", None)
        return ps.draft_dict(_row(conn, draft_id))


def restore(draft_id: str) -> dict:
    """撤销放弃（已入库的不能撤销：新建的到资料管理删除，替换过的用 reset_demo_kb.py 恢复）。"""
    with st.connect() as conn:
        row = _row(conn, draft_id)
        if row["status"] != "discarded":
            raise Conflict("只有已放弃的草稿可以撤销")
        _mark(conn, row, "pending", None)
        return ps.draft_dict(_row(conn, draft_id))
