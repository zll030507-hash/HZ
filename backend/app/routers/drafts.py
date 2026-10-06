"""资料草稿接口 /api/knowledge/drafts（阶段 6：人工确认入库）。不调用模型。需要管理密钥，说明见 docs/admin-api.md。"""
import asyncio
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field

from .. import engine
from ..core.admin_auth import require_admin
from ..schemas.knowledge import Entity, EntityIn, MaybeAnswered
from ..services import draft_service as ds
from ..services import storage_service as st

router = APIRouter(prefix="/api/knowledge/drafts", tags=["knowledge-admin"], dependencies=[Depends(require_admin)])


class ImportIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    code: str | None = Field(None, max_length=40)       # 不填用默认编号 IM-xxxxxx
    active: bool = True                                 # False：入库后先不上架


class MergeIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    entity_id: str
    mode: Literal["questions", "replace"]


class ImportResult(BaseModel):
    entity: Entity
    draft: dict
    also_answered: list[MaybeAnswered]
    related: list[dict]          # 内容相关的其他资料：提示一起检查，避免知识库前后矛盾


async def _call(func, *args):
    try:
        return await asyncio.to_thread(func, *args)
    except LookupError as e:
        raise HTTPException(404, str(e)) from None
    except st.Conflict as e:
        raise HTTPException(409, str(e)) from None


async def _done(draft_id: str, entity: Entity) -> ImportResult:
    """入库 / 合并之后：刷新回复模型用的机构资料，提示现在可能也能答上的盲区和内容相关的其他资料（只提示，不自动处理）。"""
    engine.refresh_catalog()
    also = [MaybeAnswered(**m) for m in await asyncio.to_thread(st.maybe_answered)]
    related = await asyncio.to_thread(ds.related_after, entity.entity_id)
    return ImportResult(entity=entity, draft=await _call(ds.get, draft_id), also_answered=also, related=related)


@router.get("/{draft_id}")
async def get_draft(draft_id: str):
    return await _call(ds.get, draft_id)


@router.put("/{draft_id}")
async def update_draft(draft_id: str, item: EntityIn):
    """保存修改并重新审核，返回最新的草稿和问题列表。"""
    return await _call(ds.update, draft_id, item)


@router.post("/{draft_id}/import", response_model=ImportResult)
async def import_draft(draft_id: str, body: ImportIn):
    entity = await _call(ds.import_new, draft_id, body.code, body.active)
    return await _done(draft_id, entity)


@router.post("/{draft_id}/merge", response_model=ImportResult)
async def merge_draft(draft_id: str, body: MergeIn):
    entity = await _call(ds.merge, draft_id, body.entity_id, body.mode)
    return await _done(draft_id, entity)


@router.post("/{draft_id}/discard")
async def discard_draft(draft_id: str):
    return await _call(ds.discard, draft_id)


@router.post("/{draft_id}/restore")
async def restore_draft(draft_id: str):
    return await _call(ds.restore, draft_id)
