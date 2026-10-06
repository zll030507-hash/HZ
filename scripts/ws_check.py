"""WebSocket 连通性测试脚本。一次运行一项测试，结果以 JSON 输出到标准输出。

用法（在 newhackersong/ 目录下）：
  backend/.venv/Scripts/python scripts/ws_check.py broadcast --url ws://127.0.0.1:8000/ws
  backend/.venv/Scripts/python scripts/ws_check.py latency   --url wss://xxx.cpolar.cn/ws --target public
  backend/.venv/Scripts/python scripts/ws_check.py idle      --url wss://xxx.cpolar.cn/ws --minutes 30 [--heartbeat]
  backend/.venv/Scripts/python scripts/ws_check.py reconnect --url wss://xxx.cpolar.cn/ws
"""
import argparse
import asyncio
import ipaddress
import json
import statistics
import sys
import time
from urllib.parse import urlsplit

import websockets

sys.stdout.reconfigure(encoding="utf-8")                  # Windows 下中文不乱码
sys.stderr.reconfigure(encoding="utf-8")                  # 进度提示同样需要
LATENCY_LIMIT = {"local": 50, "public": 300}               # p95 通过标准（毫秒）
BACKOFF = [1, 2, 4, 8, 10]


def progress(text: str) -> None:
    """进度写到标准错误，不混进 JSON 结果。"""
    print(time.strftime("%H:%M:%S"), text, file=sys.stderr, flush=True)


def mask(url: str) -> str:
    """记录结果时隐藏公网地址：abc123.cpolar.cn → xxx.cpolar.cn；IP 地址和 localhost 原样显示。"""
    host = urlsplit(url).hostname or ""
    try:
        ipaddress.ip_address(host)
        return host
    except ValueError:
        pass
    parts = host.split(".")
    return "xxx." + ".".join(parts[1:]) if len(parts) > 2 else host


def connect(url: str, role: str):
    # ping_interval=None：关闭 websockets 库自带的协议层心跳，心跳只由本脚本控制
    return websockets.connect(f"{url}?role={role}", ping_interval=None, open_timeout=10)


async def recv_echo(ws, msg_id: str, timeout: float = 5) -> dict:
    """等待指定 id 的广播消息，跳过其他消息。"""
    deadline = time.perf_counter() + timeout
    while True:
        msg = json.loads(await asyncio.wait_for(ws.recv(), deadline - time.perf_counter()))
        if msg.get("id") == msg_id:
            return msg


# ---------- 1 / 2：广播 ----------
async def test_broadcast(url: str, count: int = 20) -> dict:
    async with connect(url, "parent") as parent, connect(url, "cockpit") as cockpit:
        ids = [f"b{i}" for i in range(count)]
        for i in ids:
            await parent.send(json.dumps({"type": "msg", "id": i, "data": "广播测试"}, ensure_ascii=False))
        got = {}
        for name, ws in (("parent", parent), ("cockpit", cockpit)):
            got[name] = []
            try:
                while len(got[name]) < count:
                    got[name].append(json.loads(await asyncio.wait_for(ws.recv(), 5))["id"])
            except asyncio.TimeoutError:
                pass
    ok = all(got[n] == ids for n in got)
    return {"passed": ok, "data": {n: f"{len(got[n])}/{count}，顺序{'正确' if got[n] == ids else '有误'}" for n in got}}


# ---------- 3：延迟 ----------
async def test_latency(url: str, target: str, count: int = 50) -> dict:
    samples = []
    async with connect(url, "parent") as parent, connect(url, "cockpit") as cockpit:
        for i in range(count):
            msg_id = f"l{i}"
            start = time.perf_counter()
            await parent.send(json.dumps({"type": "msg", "id": msg_id, "data": "延迟测试"}, ensure_ascii=False))
            await asyncio.gather(recv_echo(parent, msg_id), recv_echo(cockpit, msg_id))   # 两端都收到才算
            samples.append((time.perf_counter() - start) * 1000)
            await asyncio.sleep(0.1)
    samples.sort()
    p50 = statistics.median(samples)
    p95 = samples[int(len(samples) * 0.95) - 1]
    data = {"count": count, "p50_ms": round(p50, 1), "p95_ms": round(p95, 1), "max_ms": round(samples[-1], 1),
            "limit_p95_ms": LATENCY_LIMIT[target], "over_1s": sum(s > 1000 for s in samples)}
    return {"passed": p95 < LATENCY_LIMIT[target], "data": data}


# ---------- 4：空闲断连 ----------
async def test_idle(url: str, minutes: float, heartbeat: bool) -> dict:
    start = time.monotonic()
    elapsed = lambda: round((time.monotonic() - start) / 60, 1)
    async with connect(url, "cockpit") as ws:
        try:
            next_report = 1
            while elapsed() < minutes:
                if heartbeat:
                    await ws.send(json.dumps({"type": "ping", "id": "hb"}))
                    await recv_echo(ws, "hb", timeout=10)                  # 10 秒内必须收到 pong
                    await asyncio.sleep(20)
                else:
                    try:                                                   # 不发任何数据，只看会不会被关闭
                        await asyncio.wait_for(ws.recv(), 20)
                    except asyncio.TimeoutError:
                        pass
                if elapsed() >= next_report:
                    progress(f"已空闲 {elapsed()} 分钟，连接仍在")
                    next_report += 1
            await ws.send(json.dumps({"type": "msg", "id": "final", "data": "空闲结束"}, ensure_ascii=False))
            await recv_echo(ws, "final", timeout=10)                       # 最后发一条，排除"假在线"
            return {"passed": True, "data": {"heartbeat": heartbeat, "minutes": minutes, "dropped_at_min": None}}
        except (websockets.ConnectionClosed, asyncio.TimeoutError) as e:
            return {"passed": False, "data": {"heartbeat": heartbeat, "minutes": minutes,
                                              "dropped_at_min": elapsed(), "reason": type(e).__name__}}


# ---------- 5：断线重连 ----------
async def test_reconnect(url: str, wait_minutes: float = 10) -> dict:
    async with connect(url, "cockpit") as ws:
        progress("已连接。请现在重启后端或 cpolar，脚本等待断开……")
        try:
            while True:                                                    # 用心跳尽快发现断开
                await ws.send(json.dumps({"type": "ping", "id": "hb"}))
                await recv_echo(ws, "hb", timeout=5)
                await asyncio.sleep(2)
        except (websockets.ConnectionClosed, asyncio.TimeoutError, OSError):
            pass
    dropped = time.monotonic()
    progress("检测到断开，开始重连")
    for attempt in range(1, 100):
        await asyncio.sleep(BACKOFF[min(attempt - 1, len(BACKOFF) - 1)])
        try:
            async with connect(url, "cockpit") as ws:
                await ws.send(json.dumps({"type": "msg", "id": "back", "data": "重连成功"}, ensure_ascii=False))
                await recv_echo(ws, "back")
                seconds = round(time.monotonic() - dropped, 1)
                return {"passed": seconds <= 15, "data": {"recovered_after_s": seconds, "attempts": attempt}}
        except Exception as e:
            progress(f"第 {attempt} 次重连失败：{type(e).__name__}")
        if time.monotonic() - dropped > wait_minutes * 60:
            break
    return {"passed": False, "data": {"recovered_after_s": None, "attempts": attempt}}


SUGGESTIONS = {
    "broadcast": "先确认本机广播通过；若只有公网失败，检查 cpolar 是否在运行、地址是否用了 wss://",
    "latency": "对比本机与公网结果：本机也慢说明是代码问题，只有公网慢说明是穿透链路问题",
    "idle": "无心跳时断开属于预期，记录断开时间；有心跳仍断开则需缩短心跳间隔",
    "reconnect": "确认后端已重新启动；若重启的是 cpolar，检查公网地址是否已变化",
}


def main() -> None:
    ap = argparse.ArgumentParser(description="WebSocket 连通性测试")
    ap.add_argument("test", choices=["broadcast", "latency", "idle", "reconnect"])
    ap.add_argument("--url", required=True, help="如 ws://127.0.0.1:8000/ws 或 wss://xxx.cpolar.cn/ws")
    ap.add_argument("--target", choices=["local", "public"], default="local", help="延迟标准：本机或公网")
    ap.add_argument("--minutes", type=float, default=30, help="空闲测试时长（分钟）")
    ap.add_argument("--heartbeat", action="store_true", help="空闲测试时开启应用层心跳")
    args = ap.parse_args()

    runners = {
        "broadcast": lambda: test_broadcast(args.url),
        "latency": lambda: test_latency(args.url, args.target),
        "idle": lambda: test_idle(args.url, args.minutes, args.heartbeat),
        "reconnect": lambda: test_reconnect(args.url),
    }
    result = {"test": args.test, "url": mask(args.url), "time": time.strftime("%Y-%m-%d %H:%M:%S")}
    try:
        result.update(asyncio.run(runners[args.test]()))
    except Exception as e:                                                 # 连不上等异常：给出原因和建议
        result.update({"passed": False, "error": f"{type(e).__name__}: {e}"})
    if not result["passed"]:
        result["suggestion"] = SUGGESTIONS[args.test]
    print(json.dumps(result, ensure_ascii=False, indent=2))
    sys.exit(0 if result["passed"] else 1)


if __name__ == "__main__":
    main()
