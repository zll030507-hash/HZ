"""管理后台接口 /api/knowledge/...：资料增删改查、盲区补录。全部需要管理密钥（见 core/admin_auth.py），说明见 docs/admin-api.md。

- 修改立即生效：家长端检索（切片在同一事务内重建）、/api/catalog（每次从数据库读）、回复模型提示词（刷新 engine.CATALOG）
- 后台修改来自文件的资料内容后，来源变为"后台改过"，之后文件同步不再覆盖内容（上下架、后台触发词不算修改内容）
- 来自文件的资料只能下架、不能物理删除；后台新增的可以删除
- 价格只能填在价格字段（以分为单位的正整数）；名称、正文、触发词里不能出现金额（检索切片里不放价格），9.9 元体验课除外
- 盲区补录：写答案生成问答 / 关联已有资料（家长原话加为触发词）/ 忽略（删除）；处理后向所有驾驶舱推送最新盲区，
  并提示其他盲区里现在也能答上的（只提示，不自动处理）
"""
import asyncio
import sqlite3
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel

from .. import engine, realtime
from ..core.admin_auth import require_admin
from ..schemas.knowledge import (Category, Entity, EntityIn, EntityPatch, GapAnswerIn, GapLinkIn, GapPage, GapQuery,
                                 GapResult, MaybeAnswered, Origin)
from ..services import kb_rules
from ..services import storage_service as st

router = APIRouter(prefix="/api/knowledge", tags=["knowledge-admin"], dependencies=[Depends(require_admin)])



class EntityPage(BaseModel):
    items: list[Entity]
    total: int


def _check_pricing(attrs: dict | None) -> None:
    """attrs.pricing：集体课 {unitPriceFen, packages: [{sessions, priceFen}]}，私教 {private: [...]}（规则见 kb_rules）。"""
    problem = kb_rules.pricing_problem(attrs)
    if problem:
        raise HTTPException(422, problem)


def _check_no_amount(fields: dict) -> None:
    """检索切片里不放价格：文字字段和触发词里不能出现金额（9.9 元体验课除外），价格请填价格字段。"""
    for amount in kb_rules.amounts_in_text(fields):
        raise HTTPException(422, f"文字里不能写金额（{amount} 元）：价格请填在价格字段里")


def _found(entity: Entity | None) -> Entity:
    if entity is None:
        raise HTTPException(404, "资料不存在")
    return entity


@router.get("/entities", response_model=EntityPage)
def list_entities(category: Category | None = None, is_active: bool | None = None, origin: Origin | None = None,
                  q: str | None = Query(None, max_length=50), limit: int = Query(20, ge=1, le=100),
                  offset: int = Query(0, ge=0)):
    items, total = st.list_entities(category, is_active, limit, offset, origin=origin, keyword=q)
    return EntityPage(items=items, total=total)


@router.get("/entities/{entity_id}", response_model=Entity)
def get_entity(entity_id: str):
    return _found(st.get_entity(entity_id))


@router.post("/entities", response_model=Entity, status_code=201)
def create_entity(item: EntityIn):
    _check_pricing(item.attrs)
    _check_no_amount(item.model_dump())
    try:
        entity = st.create_entity(item, origin="admin_new")
    except sqlite3.IntegrityError:
        raise HTTPException(409, f"业务编号 {item.code} 已存在") from None
    engine.refresh_catalog()
    return entity


@router.put("/entities/{entity_id}", response_model=Entity)
def update_entity(entity_id: str, patch: EntityPatch):
    changes = patch.model_dump(exclude_unset=True)
    _check_pricing(changes.get("attrs"))
    _check_no_amount(changes)
    try:
        entity = _found(st.update_entity(entity_id, patch, by_admin=True))
    except ValueError as e:
        raise HTTPException(422, str(e)) from None
    engine.refresh_catalog()
    return entity


@router.post("/entities/{entity_id}/deactivate", response_model=Entity)
def deactivate(entity_id: str):
    entity = _found(st.update_entity(entity_id, EntityPatch(is_active=False), by_admin=True))
    engine.refresh_catalog()
    return entity


@router.post("/entities/{entity_id}/activate", response_model=Entity)
def activate(entity_id: str):
    entity = _found(st.update_entity(entity_id, EntityPatch(is_active=True), by_admin=True))
    engine.refresh_catalog()
    return entity


@router.delete("/entities/{entity_id}", status_code=204)
def delete_entity(entity_id: str):
    entity = _found(st.get_entity(entity_id))
    if entity.origin != "admin_new":
        raise HTTPException(409, "来自知识库文件的资料只能下架，不能删除（删除会在下次同步时被文件恢复）")
    st.delete_entity(entity_id, hard=True)
    engine.refresh_catalog()


# ---------- 盲区补录 ----------
async def _call(func, *args):
    """在线程里执行存储操作，把存储层的异常换成接口错误码。"""
    try:
        return await asyncio.to_thread(func, *args)
    except LookupError as e:
        raise HTTPException(404, str(e)) from None
    except st.Conflict as e:
        if e.existing:                                    # 已有同一问题的问答：带上那条资料，页面引导去关联
            raise HTTPException(409, {"message": str(e), "existing": e.existing}) from None
        raise HTTPException(409, str(e)) from None


async def _after_gap_change(entity: Entity | None = None) -> GapResult | None:
    await realtime.broadcast_misses()
    if entity is None:
        return None
    engine.refresh_catalog()
    also = [MaybeAnswered(**m) for m in await asyncio.to_thread(st.maybe_answered)]
    return GapResult(entity=entity, also_answered=also)


@router.get("/gaps", response_model=GapPage)
async def list_gaps(status: Literal["open", "resolved", "all"] = "open", limit: int = Query(20, ge=1, le=100),
                    offset: int = Query(0, ge=0)):
    items, total = await asyncio.to_thread(st.list_gaps_page, None if status == "all" else status, limit, offset)
    return GapPage(items=items, total=total)


@router.post("/gaps/{gap_id}/answer", response_model=GapResult)
async def answer_gap(gap_id: int, body: GapAnswerIn):
    gap = await _call(st.get_gap, gap_id)
    if gap is None:
        raise HTTPException(404, "盲区问题不存在")
    question = body.question or gap.query
    if len(question) > 50:
        raise HTTPException(422, "家长原话超过 50 字，请把问题改写得短一些（question）")
    _check_no_amount({"name": question, "body": body.answer, "questions": body.extra_questions})
    entity = await _call(st.answer_gap, gap_id, question, body.answer, body.label, body.extra_questions)
    return await _after_gap_change(entity)


@router.post("/gaps/{gap_id}/link", response_model=GapResult)
async def link_gap(gap_id: int, body: GapLinkIn):
    entity = await _call(st.link_gap, gap_id, body.entity_id)
    return await _after_gap_change(entity)


@router.post("/gaps/{gap_id}/resolve", response_model=GapQuery)
async def resolve_gap(gap_id: int):
    if not await _call(st.resolve_gap, gap_id):
        raise HTTPException(404, "盲区问题不存在")
    await _after_gap_change()
    return await _call(st.get_gap, gap_id)


@router.post("/gaps/{gap_id}/reopen", response_model=GapQuery)
async def reopen_gap(gap_id: int):
    if not await _call(st.reopen_gap, gap_id):
        raise HTTPException(404, "盲区问题不存在")
    await _after_gap_change()
    return await _call(st.get_gap, gap_id)


@router.delete("/gaps/{gap_id}", status_code=204)
async def delete_gap(gap_id: int):
    if not await _call(st.delete_gap, gap_id):
        raise HTTPException(404, "盲区问题不存在")
    await _after_gap_change()


# ---------- 关联资料的候选推荐 ----------
class Candidate(BaseModel):
    entity_id: str
    code: str | None
    name: str
    category: str
    score: float
    public: bool              # False：仅内部可见（家长端检索不到，关联后家长仍然看不到）
    snippet: str


@router.get("/search", response_model=list[Candidate])
async def search_candidates(q: str = Query(..., min_length=1, max_length=200), k: int = Query(5, ge=1, le=10)):
    """用和家长端同一套检索找出最可能的资料（含仅内部可见的，并标出），供"关联已有资料"推荐候选。不记盲区。"""
    result = await asyncio.to_thread(st.search, q, "staff", k, False)
    out = []
    for hit in result.hits:
        entity = await asyncio.to_thread(st.get_entity, hit.entity_id)
        out.append(Candidate(entity_id=hit.entity_id, code=hit.code, name=hit.entity_name, category=hit.category,
                             score=hit.score, public=bool(entity and entity.visibility == "public"),
                             snippet=hit.matched_text[:60]))
    return out
