"""资料导入接口 /api/knowledge/uploads：上传和管理文件（阶段 4）、解析成资料草稿并审核（阶段 5）。需要管理密钥，说明见 docs/admin-api.md。"""
import asyncio
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Request
from starlette.datastructures import UploadFile
from starlette.exceptions import HTTPException as StarletteHTTPException

from ..core.admin_auth import require_admin
from ..services import parse_service as ps
from ..services import upload_service as up

router = APIRouter(prefix="/api/knowledge/uploads", tags=["knowledge-admin"], dependencies=[Depends(require_admin)])

BODY_SLACK = 1024 * 1024        # 表单分隔符等额外字节


@router.post("")
async def upload(request: Request):
    """一次上传多个文件（表单字段名 files），逐个返回结果；一个文件不收不影响其他文件。
    请求体超过"一次最多的文件数 × 单个上限"直接拒绝（413），不再接收。"""
    length = request.headers.get("content-length")
    if length and length.isdigit() and int(length) > up.MAX_FILES_PER_BATCH * up.MAX_FILE_BYTES + BODY_SLACK:
        raise HTTPException(413, f"一次最多上传 {up.MAX_FILES_PER_BATCH} 个文件、每个不超过 {up.MAX_FILE_BYTES // 1024 // 1024} MB")
    try:
        form = await request.form(max_files=up.MAX_FILES_PER_BATCH * 5, max_fields=20)
    except StarletteHTTPException:                     # 表单解析失败（Starlette 抛出的是它自己的异常类）
        raise HTTPException(400, f"上传内容格式不正确，或文件太多（一次最多 {up.MAX_FILES_PER_BATCH} 个）") from None
    try:
        files = [f for f in form.getlist("files") if isinstance(f, UploadFile)]
        if not files:
            raise HTTPException(422, "没有收到文件（表单字段名应为 files）")
        if len(files) > up.MAX_FILES_PER_BATCH:
            raise HTTPException(422, f"一次最多上传 {up.MAX_FILES_PER_BATCH} 个文件，这次选了 {len(files)} 个")
        batch = up.new_batch()
        results = [await asyncio.to_thread(up.save, batch, f.filename, f.file) for f in files]
    finally:
        await form.close()                            # 删除 Starlette 收文件时用的临时文件
    return {"batch_id": batch, "results": results, "usage": await asyncio.to_thread(up.usage)}


@router.get("")
async def list_uploads(status: Literal["pending", "parsed", "failed", "imported", "discarded"] | None = None):
    running = set(ps.RUNNING)          # 先记下再读库：读库期间解析完成的，这次仍显示"解析中"，下次刷新就是最终状态
    items = await asyncio.to_thread(up.list_uploads, status)
    for item in items:
        item["parsing"] = item["file_id"] in running
    return {"items": items, "usage": await asyncio.to_thread(up.usage)}


@router.delete("/{file_id}", status_code=204)
async def delete_upload(file_id: str):
    if file_id in ps.RUNNING:
        raise HTTPException(409, "正在解析，完成后再删除")
    if not await asyncio.to_thread(up.delete, file_id):
        raise HTTPException(404, "文件不存在")


# ---------- 解析（阶段 5） ----------
async def _call(func, *args):
    try:
        return await asyncio.to_thread(func, *args)
    except LookupError as e:
        raise HTTPException(404, str(e)) from None


@router.get("/{file_id}/estimate")
async def estimate(file_id: str):
    """预计调用次数和 token，以及能不能解析（不调用模型，不产生费用）。"""
    return await _call(ps.estimate, file_id)


@router.post("/{file_id}/parse", status_code=202)
async def parse(file_id: str):
    """开始解析（后台进行，列表里 parsing 为 true，完成后状态变为已解析 / 解析失败）。会产生模型费用。"""
    est = await _call(ps.estimate, file_id)
    if file_id in ps.RUNNING:
        raise HTTPException(409, "这个文件正在解析")
    row = await _call(ps._get, file_id)
    if row["status"] not in ("pending", "parsed", "failed"):
        raise HTTPException(409, "这个文件的草稿已经入库或放弃，不能重新解析")
    if est["unreadable"]:                                  # 读不出文字（扫描件、加密、损坏）：直接标为解析失败，不调用模型
        await asyncio.to_thread(ps._set_status, file_id, "failed", est["reason"])
        raise HTTPException(422, est["reason"])
    if not est["ok"]:
        raise HTTPException(409, est["reason"])
    ps.start(file_id)
    return {"started": True, "estimate": est}


@router.get("/{file_id}/result")
async def result(file_id: str):
    """识别出的原文（最多 2 万字）和资料草稿（含审核问题）。"""
    return await _call(ps.result, file_id)
