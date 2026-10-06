"""应用通道 /ws/app：房间、频率限制，以及家长端与驾驶舱的联动时序。消息格式见 docs/ws-protocol.md。"""
import asyncio
import json
import logging
import re
import time
from collections import defaultdict, deque

from fastapi import APIRouter, WebSocket, WebSocketDisconnect
from starlette.websockets import WebSocketDisconnected

from . import brain, engine
from .core.privacy import mask_pii
from .services import storage_service

router = APIRouter()
log = logging.getLogger("realtime")
MISSES_SHOWN = 6          # 驾驶舱"知识库未命中预警"显示的真实盲区问题数

TYPING_DELAY = 0.8        # AI"思考"时长（秒）；F5 起为模型实际耗时
ANALYSIS_DELAY = 0.3      # 家长端先收到回复，驾驶舱稍后收到分析结果（"左先右后"）
ROOM_TTL = 300            # 房间空置超过 5 分钟后清除

# 频率限制（暂定，接入模型和 RAG 后重新确定，见 HZ.md 待办事项）
PER_SECOND = 3
PER_MINUTE = 60
MAX_VIOLATIONS = 10
PER_IP = 10
MAX_ROOMS = 100
MAX_BYTES = 2048
MAX_TEXT = 200

ROOM_CODE = re.compile(r"^[A-HJKMNP-Z2-9]{4}$")
ROLES = ("parent", "cockpit")


class Room:
    def __init__(self, code: str):
        self.code = code
        self.sockets: dict[WebSocket, str] = {}
        self.session: engine.Session | None = None
        self.stats: dict[str, int] = {}
        self.lock = asyncio.Lock()               # 家长端的操作按顺序处理，避免两段回复交错
        self.empty_since: float | None = None


rooms: dict[str, Room] = {}
ip_connections: dict[str, int] = defaultdict(int)


class RateLimiter:
    """单个连接的滑动窗口限流：每秒最多 PER_SECOND 条、每分钟最多 PER_MINUTE 条。"""

    def __init__(self):
        self.hits: deque[float] = deque()
        self.violations = 0

    def allow(self, now: float) -> bool:
        while self.hits and now - self.hits[0] >= 60:
            self.hits.popleft()
        in_last_second = sum(1 for t in self.hits if now - t < 1)
        if in_last_second >= PER_SECOND or len(self.hits) >= PER_MINUTE:
            self.violations += 1
            return False
        self.hits.append(now)
        return True


def client_ip(ws: WebSocket) -> str:
    """经 cpolar 等代理访问时，真实来源在 X-Forwarded-For 的第一项；只用于计数，不记录。"""
    forwarded = ws.headers.get("x-forwarded-for")
    if forwarded:
        return forwarded.split(",")[0].strip()
    return ws.client.host if ws.client else "unknown"


def _sweep(now: float) -> None:
    for code in [c for c, r in rooms.items() if not r.sockets and r.empty_since and now - r.empty_since > ROOM_TTL]:
        del rooms[code]


async def _send(ws: WebSocket, payload: dict) -> None:
    try:
        await ws.send_text(json.dumps(payload, ensure_ascii=False))
    except Exception:
        pass                                     # 对方已断开，由 finally 统一清理


async def _to(room: Room, role: str | None, payload: dict) -> None:
    targets = [ws for ws, r in list(room.sockets.items()) if role is None or r == role]
    await asyncio.gather(*(_send(ws, payload) for ws in targets))


async def _error(ws: WebSocket, code: str, message: str) -> None:
    await _send(ws, {"type": "error", "code": code, "message": message})


async def _reject(ws: WebSocket, code: str, message: str) -> None:
    await ws.accept()
    await _error(ws, code, message)
    await ws.close(code=1008)


async def _peers(room: Room) -> None:
    roles = list(room.sockets.values())
    await _to(room, None, {"type": "room.peers", "parent": roles.count("parent"), "cockpit": roles.count("cockpit")})


async def _push_lead(room: Room) -> None:
    s = room.session
    if s and s.started:
        await _to(room, "cockpit", {"type": "lead.update", "lead": s.lead(), "detail": s.detail()})


async def _push_stats(room: Room, before: dict[str, int]) -> None:
    """只在看板数字真正变化时推送。"""
    if room.stats != before:
        await _to(room, "cockpit", {"type": "stats.update", "total": room.stats})


async def _misses() -> dict:
    """盲区问题表中出现次数最多的几个（全站共享，不分房间）。"""
    gaps = await asyncio.to_thread(storage_service.list_gaps, "open", MISSES_SHOWN)
    return {"type": "misses.update", "items": [{"q": g.query, "count": g.count} for g in gaps]}


async def broadcast_misses() -> None:
    """向所有房间的驾驶舱推送最新盲区列表（盲区全站共享）；管理后台处理盲区后调用。"""
    payload = await _misses()
    for room in list(rooms.values()):
        await _to(room, "cockpit", payload)


async def _snapshot(room: Room, ws: WebSocket) -> None:
    s = room.session
    if s and s.started:
        await _send(ws, {"type": "lead.update", "lead": s.lead(), "detail": s.detail()})
    if room.stats:
        await _send(ws, {"type": "stats.update", "total": room.stats})
    await _send(ws, await _misses())
    await _peers(room)


HUMAN_NODES = {"human", "medical"}             # 这一轮走了转人工 / 医疗模板：会话需要人工处理


async def _record(s: engine.Session, parent_text: str, turn: brain.Turn, phone_masked: str | None) -> None:
    """写入会话记录，并更新会话摘要和保存期限（按跟进需要分档，见 storage_service.update_session）。
    在这一轮分析之后执行，分数、留资、预约都已更新；在线程里执行，写库失败只记日志，不影响对话。"""
    lead = s.lead()
    needs_human = turn.node in HUMAN_NODES or bool(turn.understanding and turn.understanding.h)

    def write() -> None:
        storage_service.record_chat(s.sid, "parent", parent_text, phone_masked=phone_masked, bant_score=lead["score"])
        storage_service.record_chat(s.sid, "advisor", turn.reply, bant_score=lead["score"])
        storage_service.update_session(s.sid, score=lead["score"], grade=lead["grade"], phone_left=s.phone_left,
                                       booked="booked" in s.signals, needs_human=needs_human)
    try:
        await asyncio.to_thread(write)
    except Exception:                            # noqa: BLE001  写库失败不能中断演示
        log.exception("会话记录写入失败")


def _session(room: Room) -> engine.Session:
    if room.session is None:                     # 例如后端重启后家长端直接继续操作
        room.session = engine.Session(room.code, stats=room.stats)
    return room.session


async def _start(room: Room, silent: bool, resume: bool = False) -> None:
    if resume and room.session:                  # 断线重连：保留原会话，驾驶舱上的线索不受影响
        return
    if room.session and room.session.started:
        await _to(room, "cockpit", {"type": "lead.clear", "id": room.session.lead_id})
    room.session = engine.Session(room.code, stats=room.stats)
    welcome = room.session.welcome()             # 静默开始时家长端已在本地显示欢迎语，这里只记入对话记录
    if not silent:
        await _to(room, "parent", {"type": "advisor.reply", **welcome})


async def _turn(room: Room, parent_text: str, chip: dict | None) -> None:
    """一轮对话：家长消息 → 正在输入（同时模型在理解和生成）→ AI 回复 → 稍后推送分析结果。"""
    s = _session(room)
    text, _ = mask_pii(parent_text)              # 驾驶舱和模型只看到脱敏后的文本
    before = dict(room.stats)
    s.parent_says(text)
    s.typing = "advisor"
    await _push_lead(room)
    await _push_stats(room, before)
    await _to(room, None, {"type": "advisor.typing"})

    turn, _ = await asyncio.gather(brain.think(s, text, chip), asyncio.sleep(TYPING_DELAY))
    s.typing = False
    await _to(room, "parent", {"type": "advisor.reply", **s.advisor_reply(turn.reply, turn.card, turn.chips, turn.source)})
    await _push_lead(room)
    if turn.gap:
        await _to(room, "cockpit", await _misses())

    await asyncio.sleep(ANALYSIS_DELAY)
    before = dict(room.stats)
    if turn.understanding:
        s.absorb(turn.understanding)
    elif chip is None or chip.get("understand", True):
        s.engine = "script"                      # 这一轮模型不可用，由剧本兜底
    if turn.node:
        s.apply(turn.node, chip.get("set") if chip else None)
    await _push_lead(room)
    await _push_stats(room, before)
    await _record(s, text, turn, (chip or {}).get("phoneMasked"))         # 回复和分析都已推送，最后写库


async def _dispatch(room: Room, ws: WebSocket, role: str, msg: dict) -> None:
    kind = msg["type"]
    if role == "cockpit":
        if kind == "cockpit.hello":
            await _snapshot(room, ws)
        else:
            await _error(ws, "bad_request", f"驾驶舱不能发送 {kind}")
        return

    async with room.lock:
        if kind == "parent.start":
            await _start(room, silent=bool(msg.get("silent")), resume=bool(msg.get("resume")))
        elif kind == "parent.chip":
            chip = engine.find_chip(str(msg.get("label", "")))
            if not chip:
                await _error(ws, "bad_request", "快捷气泡不存在")
            elif chip.get("action") == "reset":
                await _start(room, silent=False)
            else:
                await _turn(room, chip["label"], chip)
        elif kind == "parent.text":
            text = msg.get("text")
            if not isinstance(text, str) or not text.strip():
                await _error(ws, "bad_request", "内容不能为空")
            elif len(text) > MAX_TEXT:
                await _error(ws, "text_too_long", f"最多 {MAX_TEXT} 字")
            else:
                await _turn(room, text.strip(), None)
        elif kind == "parent.lead":
            masked, slot = msg.get("phoneMasked", ""), msg.get("slot", "")
            if not engine.valid_lead(masked, slot):
                await _error(ws, "bad_request", "号码必须是打码格式（如 138****0000），时段必须在可选范围内")
            else:
                await _turn(room, f"已提交：{masked} · {slot}",
                            {"next": "booked", "understand": False, "phoneMasked": masked})
        else:
            await _error(ws, "bad_request", f"未知的消息类型 {kind}")


@router.websocket("/ws/app")
async def app_ws(ws: WebSocket, room: str = "", role: str = ""):
    if not ROOM_CODE.match(room) or role not in ROLES:
        return await _reject(ws, "bad_request", "房间号或角色不合法")
    ip = client_ip(ws)
    if ip_connections[ip] >= PER_IP:
        return await _reject(ws, "too_many_connections", "同一网络的连接数过多，请关闭多余的页面")
    _sweep(time.monotonic())
    if room not in rooms and len(rooms) >= MAX_ROOMS:
        return await _reject(ws, "too_many_rooms", "演示房间已满，请稍后再试")

    await ws.accept()
    r = rooms.setdefault(room, Room(room))
    r.sockets[ws] = role
    r.empty_since = None
    ip_connections[ip] += 1
    limiter = RateLimiter()
    try:
        if role == "cockpit":
            await _snapshot(r, ws)
        else:
            await _peers(r)
        while True:
            raw = await ws.receive_text()
            if len(raw.encode("utf-8")) > MAX_BYTES:
                await _error(ws, "message_too_large", f"单条消息不能超过 {MAX_BYTES} 字节")
                continue
            try:
                msg = json.loads(raw)
            except json.JSONDecodeError:
                msg = None
            if not isinstance(msg, dict) or not isinstance(msg.get("type"), str):
                await _error(ws, "bad_request", "消息格式不对")
                continue
            if msg["type"] == "ping":            # 心跳不计入频率限制
                await _send(ws, {"type": "pong", "id": msg.get("id")})
                continue
            if not limiter.allow(time.monotonic()):
                await _error(ws, "rate_limited", "操作太频繁，请稍后再试")
                if limiter.violations > MAX_VIOLATIONS:
                    await ws.close(code=1008)
                    break
                continue
            await _dispatch(r, ws, role, msg)
    except (WebSocketDisconnect, WebSocketDisconnected):   # 后者：推送时发现对方已断开、连接被标为已关闭后再读消息
        pass
    finally:
        r.sockets.pop(ws, None)
        ip_connections[ip] -= 1
        if ip_connections[ip] <= 0:
            del ip_connections[ip]
        if not r.sockets:
            r.empty_since = time.monotonic()
        await _peers(r)
