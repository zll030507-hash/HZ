"""EduVision 后端入口：托管前端、应用通道 /ws/app、卡片数据 /api/catalog，以及连通性排查通道 /ws 和排查页 /probe。
启动后在后台定期清理到期的会话原文（保存期限见 storage_service.RETENTION_DAYS）。"""
import asyncio
import json
import logging
import time
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles

from .core.llm_gateway import gateway
from .services import catalog, storage_service
from .understanding import STATS as UNDERSTANDING_STATS
from .realtime import router as realtime_router
from .routers.knowledge import router as knowledge_router
from .routers.uploads import router as uploads_router
from .routers.drafts import router as drafts_router

APP_DIR = Path(__file__).parent
STATIC_DIR = APP_DIR / "static"                 # 前端打包产物（npm run build 输出到这里）
PURGE_INTERVAL = 3600                           # 每小时清理一次到期会话（启动时先清理一次）
log = logging.getLogger("main")


async def _purge_loop() -> None:
    while True:
        try:
            removed = await asyncio.to_thread(storage_service.purge_expired)
            if any(removed.values()):
                log.info("已清理到期会话：%s", removed)
        except Exception:                        # noqa: BLE001  清理失败只记日志，下次再试
            log.exception("清理到期会话失败")
        await asyncio.sleep(PURGE_INTERVAL)


@asynccontextmanager
async def lifespan(_: FastAPI):
    task = asyncio.create_task(_purge_loop())
    yield
    task.cancel()


app = FastAPI(title="EduVision", lifespan=lifespan)
app.include_router(realtime_router)              # 应用通道 /ws/app
app.include_router(knowledge_router)             # 管理后台接口 /api/knowledge/...（需要管理密钥）
app.include_router(uploads_router)               # 资料导入 /api/knowledge/uploads（需要管理密钥）
app.include_router(drafts_router)                # 草稿审核入库 /api/knowledge/drafts（需要管理密钥）

# ---------- 连通性排查通道 /ws：原样广播给所有连接，供 /probe 和 scripts/ws_check.py 使用 ----------
probe_connections: dict[WebSocket, str] = {}     # 在线名单：连接 → 角色


async def probe_broadcast(payload: dict) -> None:
    """同时发给所有在线连接；发送失败的连接从名单中移除。"""
    text = json.dumps(payload, ensure_ascii=False)
    targets = list(probe_connections)
    results = await asyncio.gather(*(ws.send_text(text) for ws in targets), return_exceptions=True)
    for ws, result in zip(targets, results):
        if isinstance(result, Exception):
            probe_connections.pop(ws, None)


@app.websocket("/ws")
async def probe_ws(ws: WebSocket, role: str = "unknown"):
    await ws.accept()
    probe_connections[ws] = role
    try:
        while True:
            msg = json.loads(await ws.receive_text())
            if msg.get("type") == "ping":
                await ws.send_text(json.dumps({"type": "pong", "id": msg.get("id")}))
                continue
            await probe_broadcast({
                "type": "echo",
                "from": role,
                "id": msg.get("id"),
                "data": msg.get("data"),
                "server_ts": time.time(),
            })
    except (WebSocketDisconnect, json.JSONDecodeError):
        pass
    finally:
        probe_connections.pop(ws, None)


app.mount("/probe", StaticFiles(directory=APP_DIR / "probe", html=True), name="probe")


@app.get("/api/llm/status")
def llm_status():
    """模型是否可用、今日用量与预算、理解结果的合规统计。不包含密钥和对话内容。"""
    return {**gateway.status(), "understanding": dict(UNDERSTANDING_STATS)}


@app.get("/api/catalog")
async def get_catalog():
    """家长端卡片数据（品牌、方案卡、体验课、价格明细、时间偏好），从数据库读取；价格由后端代码计算。"""
    return await asyncio.to_thread(catalog.build_catalog)


# ---------- 前端托管：静态文件存在就返回文件，否则返回 index.html，由 vue-router 处理（History 模式兜底） ----------
@app.get("/{path:path}", include_in_schema=False)
def frontend(path: str):
    index = STATIC_DIR / "index.html"
    if not index.exists():
        return PlainTextResponse("前端尚未构建：请在 frontend/ 目录运行 npm run build", status_code=503)
    target = (STATIC_DIR / path).resolve()
    if path and target.is_file() and target.is_relative_to(STATIC_DIR.resolve()):   # 防止 ../ 越界读取
        return FileResponse(target)
    if path.startswith(("assets/", "api/")):     # 资源文件不存在时如实返回 404，不要返回页面
        raise HTTPException(status_code=404)
    return FileResponse(index)
