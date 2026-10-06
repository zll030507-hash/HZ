"""全流程验收：家长对话 + 知识库管理后台（盲区、资料导入、审核入库、合并、关联）+ 安全路由 + 留资，一条命令跑完。

在临时数据库、临时上传目录里启动真实后端（同一进程内的 uvicorn），用 WebSocket 同时模拟家长端和驾驶舱，用管理接口操作后台；
不碰 data/edu_business.db 和演示数据。测试文件：data/demo/acceptance/autumn-handbook.pdf（虚构，故意写了金额、
"全市最好""保证 4 周内提高"和演示号码，用来检验审核规则）。

两种模式：
- 默认（不调用模型，免费）：理解、润色、回复模型都不可用，走关键词兜底；解析用固定的假模型输出。验证流程是否通。
- --live（调用真实模型，会产生费用，约 3,000～5,000 token）：理解用小模型（SMALL_MODEL_URL / SMALL_MODEL_KEY），
  解析和润色用千问（DASHSCOPE_API_KEY）。密钥从环境变量读取；Windows 上没有设置时从用户环境变量读取，不打印。

用法（在 newhackersong/ 目录下）：
    backend/.venv/Scripts/python scripts/acceptance/full_flow.py            # 免费
    backend/.venv/Scripts/python scripts/acceptance/full_flow.py --live     # 真实模型（先征得同意）
输出：逐项结果打印到屏幕，完整记录写到 data/eval/acceptance/<时间>-<模式>.json；有不通过的项时退出码为 1。
"""
import argparse
import asyncio
import json
import os
import re
import sys
import tempfile
import threading
import time
import urllib.request as u
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PDF = ROOT / "data/demo/acceptance/autumn-handbook.pdf"
OUT_DIR = ROOT / "data/eval/acceptance"
PORT = 8767
BASE = f"http://127.0.0.1:{PORT}"
ADMIN = "acceptance-test-key-0123456789"
H = {"X-Admin-Key": ADMIN}
ROOM = "AC7T"
SECRETS = ("DASHSCOPE_API_KEY", "SMALL_MODEL_URL", "SMALL_MODEL_KEY")

# 免费模式下解析用的假模型输出（与测试 PDF 内容一致；课程正文故意保留"保证……提高"，检验"必须处理"的拦截与修改）
FAKE_ITEMS = [
    {"category": "course", "name": "平衡力小课堂", "title": "", "target_ages": "4—6 岁",
     "body": "6—8 人小班，每次 45 分钟，一期 10 次课。内容包括单脚站立游戏、平衡木行走、障碍穿越和静止控制训练。保证 4 周内孩子平衡力明显提高。",
     "questions": ["平衡力小课堂适合几岁", "平衡课一期几次"],
     "attrs": {"pricing": {"unitPriceFen": 16000, "packages": [{"sessions": 10, "priceFen": 150000}]}}, "source": "第1页"},
    {"category": "policy", "name": "请假与补课规则", "body": "自 9 月起，集体课需至少提前 6 小时在小程序请假，可不计课时并安排补课；补课需在请假后 30 天内完成。未按时请假或未到课，默认消耗 1 次课时。",
     "questions": ["请假要提前多久"], "source": "第2页"},
    {"category": "policy", "name": "停车规则", "body": "星河校区地下停车场可免费停车 2 小时，上课当天凭学员姓名在前台领取停车券。",
     "questions": ["能免费停车吗"], "source": "第2页"},
    {"category": "policy", "name": "接送规则", "body": "中心不提供上下学接送服务。请家长在下课后 10 分钟内到教室门口接孩子，未满 8 岁的孩子须由家长当面接走。",
     "questions": ["有接送服务吗"], "source": "第2页"},
    {"category": "policy", "name": "发票规则", "body": "报名缴费后可开具电子普通发票，7 个工作日内发送到家长预留的邮箱。",
     "questions": ["发票怎么开"], "source": "第2页"},
]


class Report:
    def __init__(self):
        self.items, self.data = [], {}

    def check(self, name: str, ok: bool, detail: str = "") -> bool:
        self.items.append({"name": name, "ok": bool(ok), "detail": detail})
        print(f"{'通过' if ok else '不通过'}  {name}" + (f"  —— {detail}" if detail else ""), flush=True)
        return ok


def load_secrets() -> None:
    """--live：环境变量里没有时，从 Windows 用户环境变量读取（新设置的用户变量，已打开的终端读不到）。"""
    try:
        import winreg
    except ImportError:
        return
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Environment") as key:
        for name in SECRETS:
            if not os.environ.get(name):
                try:
                    os.environ[name] = winreg.QueryValueEx(key, name)[0]
                except FileNotFoundError:
                    pass


def req(method: str, path: str, body=None, raw: bytes | None = None, ctype: str | None = None):
    data = raw if raw is not None else (json.dumps(body).encode() if body is not None else None)
    headers = {**H, **({"Content-Type": ctype or "application/json"} if data else {})}
    r = u.Request(BASE + path, data=data, method=method, headers=headers)
    try:
        with u.urlopen(r, timeout=120) as resp:
            text = resp.read()
            return resp.status, json.loads(text) if text else None
    except u.HTTPError as e:
        return e.code, json.loads(e.read() or b"null")


def upload(name: str, data: bytes):
    boundary = "ACCEPTANCEBOUNDARY"
    body = (f'--{boundary}\r\nContent-Disposition: form-data; name="files"; filename="{name}"\r\n'
            "Content-Type: application/pdf\r\n\r\n").encode() + data + f"\r\n--{boundary}--\r\n".encode()
    return req("POST", "/api/knowledge/uploads", raw=body, ctype=f"multipart/form-data; boundary={boundary}")


def usage() -> dict:
    s = req("GET", "/api/llm/status")[1]
    return {"qwen": s["usage"], "small": s["small"]["usage"], "understanding": s["understanding"]}


def install_fake_models() -> None:
    """免费模式：模型都当作不可用，只有解析用固定输出（不联网）。"""
    from app.core.llm_gateway import LLMUnavailable, TaskType, gateway
    gateway.client, gateway.small_client = None, None

    async def fake_complete(task, messages, max_tokens=None):
        if task == TaskType.KB_EXTRACT:
            return json.dumps({"items": FAKE_ITEMS}, ensure_ascii=False)
        raise LLMUnavailable("验收免费模式")
    gateway.complete = fake_complete
    gateway.status = lambda: {"reason": None, "usage": {"calls": 0, "failures": 0, "prompt_tokens": 0, "completion_tokens": 0},
                              "small": {"usage": {}}, "enabled": True}


class Room:
    """一个房间：家长端说话、驾驶舱在后台收消息。"""

    def __init__(self):
        self.cockpit_msgs: list[dict] = []

    async def open(self):
        import websockets
        self.cockpit = await websockets.connect(f"ws://127.0.0.1:{PORT}/ws/app?room={ROOM}&role=cockpit")
        self.parent = await websockets.connect(f"ws://127.0.0.1:{PORT}/ws/app?room={ROOM}&role=parent")
        self.reader = asyncio.create_task(self._read_cockpit())
        await self.parent.send(json.dumps({"type": "parent.start"}))
        await self._reply()

    async def _read_cockpit(self):
        async for raw in self.cockpit:
            self.cockpit_msgs.append(json.loads(raw))

    async def _reply(self, want=lambda m: True) -> dict:
        while True:
            m = json.loads(await asyncio.wait_for(self.parent.recv(), 90))
            if m.get("type") == "advisor.reply" and m.get("text") and want(m):
                return m

    async def say(self, text: str) -> dict:
        t0 = time.perf_counter()
        await self.parent.send(json.dumps({"type": "parent.text", "text": text}))
        m = await self._reply()
        await asyncio.sleep(1.2)                              # 等分析结果推送到驾驶舱、会话写库；也避开每秒限流
        open_gaps = {g["query"] for g in req("GET", "/api/knowledge/gaps?status=open&limit=100")[1]["items"]}
        return {"text": text, "reply": m["text"], "source": m.get("source"), "card": m.get("card"),
                "seconds": round(time.perf_counter() - t0, 2), "gap_open": text in open_gaps}

    async def lead(self) -> dict:
        await self.parent.send(json.dumps({"type": "parent.lead", "phoneMasked": "138****0000", "slot": "周六上午"}))
        m = await self._reply(lambda m: m.get("card") == "booked")
        await asyncio.sleep(1.5)
        leads = [c for c in self.cockpit_msgs if c.get("type") == "lead.update"]
        return {"card": m["card"], "phone_left": bool(leads and leads[-1]["lead"].get("phoneLeft"))}

    async def close(self):
        self.reader.cancel()
        await self.parent.close()
        await self.cockpit.close()


def find(drafts: list[dict], pred) -> dict | None:
    return next((d for d in drafts if pred(d["entity"])), None)


def fix_errors(draft: dict) -> dict:
    """有"必须处理"的问题时，像教务一样删掉违规的句子（写了金额、承诺效果、绝对化用语），保存后重新审核。"""
    if not [i for i in draft["issues"] if i["level"] == "error"]:
        return draft
    bad = re.compile(r"\d[\d,.]*\s*元|保证|治好|根治|最好|第一|顶级|唯一")
    entity = dict(draft["entity"])
    for key in ("name", "title", "body"):
        sentences = re.split(r"(?<=[。！？；])", entity.get(key) or "")
        entity[key] = "".join(s for s in sentences if not bad.search(s)) or entity[key]
    entity["questions"] = [q for q in entity["questions"] if not bad.search(q)]
    return req("PUT", f"/api/knowledge/drafts/{draft['draft_id']}", entity)[1]


async def run(live: bool, rep: Report) -> None:
    room = Room()
    await room.open()

    # ---------- 1. 入库前 ----------
    a = {t: await room.say(t) for t in ("星河校区在哪", "怎么请假", "有停车位吗", "能开发票吗")}
    rep.data["before"] = list(a.values())
    rep.check("知识问答：校区地址有出处", "星桥路" in a["星河校区在哪"]["reply"] and bool(a["星河校区在哪"]["source"]),
              a["星河校区在哪"]["reply"][:40])
    rep.check("知识问答：请假规则（入库前为 4 小时）", "4" in a["怎么请假"]["reply"] and bool(a["怎么请假"]["source"]),
              a["怎么请假"]["reply"][:40])
    rep.check("知识库没有的问题：兜底并记盲区", a["有停车位吗"]["gap_open"] and not a["有停车位吗"]["source"])

    # ---------- 2. 上传、估算、解析 ----------
    code, r = upload("澄星秋季家长手册-测试.pdf", PDF.read_bytes())
    ok = rep.check("上传 PDF", code == 200 and r["results"][0]["ok"], str(r["results"][0].get("error") or ""))
    if not ok:
        return
    file_id = r["results"][0]["file"]["file_id"]
    est = req("GET", f"/api/knowledge/uploads/{file_id}/estimate")[1]
    rep.check("解析前估算用量", est["ok"] and est["calls"] >= 1, f"{est['calls']} 次，约 {est['tokens']} token")
    rep.check("开始解析", req("POST", f"/api/knowledge/uploads/{file_id}/parse")[0] == 202)
    for _ in range(180):
        item = next(i for i in req("GET", "/api/knowledge/uploads")[1]["items"] if i["file_id"] == file_id)
        if not item["parsing"]:
            break
        await asyncio.sleep(1)
    rep.check("解析完成", item["status"] == "parsed", item.get("error") or "")
    rep.check("文件说明：手机号已打码、提示绝对化 / 承诺说法", "打码" in (item.get("error") or "") and "最好" in (item.get("error") or ""))
    result = req("GET", f"/api/knowledge/uploads/{file_id}/result")[1]
    rep.check("原文已打码（不含完整手机号）", "13900001111" not in result["text"] and "139****1111" in result["text"])
    drafts = result["drafts"]
    rep.data["drafts"] = [{"name": d["entity"]["name"], "category": d["entity"]["category"],
                           "issues": [i["rule"] for i in d["issues"]]} for d in drafts]

    # ---------- 3. 审核入库 ----------
    course = find(drafts, lambda e: e["category"] == "course")
    leave = find(drafts, lambda e: "请假" in e["name"] + e["body"])
    parking = find(drafts, lambda e: "停车" in e["name"] + e["body"])
    pickup = find(drafts, lambda e: "接送" in e["name"] + e["body"])
    invoice = find(drafts, lambda e: "发票" in e["name"] + e["body"])
    rep.check("草稿覆盖 5 项内容（课程、请假、停车、接送、发票）", all((course, leave, parking, pickup, invoice)),
              "、".join(d["entity"]["name"] for d in drafts))
    if not all((course, leave, parking, pickup, invoice)):
        return
    if course["entity"].get("attrs", {}).get("pricing"):
        p = course["entity"]["attrs"]["pricing"]
        rep.check("课程价格换算成分", p.get("unitPriceFen") == 16000 and p["packages"][0]["priceFen"] == 150000, json.dumps(p))
    errors = [i for i in course["issues"] if i["level"] == "error"]
    if errors:
        blocked = req("POST", f"/api/knowledge/drafts/{course['draft_id']}/import", {})[0]
        rep.check("有必须处理的问题时拒绝入库", blocked == 409, "；".join(i["message"] for i in errors))
        course = fix_errors(course)
        rep.check("删掉违规句子后重新审核通过", not [i for i in course["issues"] if i["level"] == "error"])
    entities = {}
    for key, d in (("course", course), ("parking", parking), ("pickup", pickup), ("invoice", invoice)):
        d = fix_errors(d)
        code, r = req("POST", f"/api/knowledge/drafts/{d['draft_id']}/import", {})
        entities[key] = r["entity"] if code == 200 else None
        rep.check(f"新建入库：{d['entity']['name']}", code == 200, r["entity"]["code"] if code == 200 else str(r))
    p_att = req("GET", "/api/knowledge/entities?q=P-ATT")[1]["items"][0]
    code, r = req("POST", f"/api/knowledge/drafts/{fix_errors(leave)['draft_id']}/merge",
                  {"entity_id": p_att["entity_id"], "mode": "replace"})
    rep.check("合并替换：请假规则改为 6 小时、来源变为后台改过",
              code == 200 and "6" in r["entity"]["body"] and r["entity"]["origin"] == "admin_edited")
    rep.check("合并后提示相关资料（F12 仍写 4 小时）", code == 200 and "F12" in [x["code"] for x in r["related"]],
              "、".join(f"{x['code']}" for x in r.get("related", [])))
    item = next(i for i in req("GET", "/api/knowledge/uploads")[1]["items"] if i["file_id"] == file_id)
    rep.check("文件状态变为已入库", item["status"] == "imported")
    rep.check("新课程出现在家长端卡片数据", any(c["name"] == course["entity"]["name"] for c in req("GET", "/api/catalog")[1]["courses"]))
    gaps = {g["query"]: g for g in req("GET", "/api/knowledge/gaps?status=open&limit=100")[1]["items"]}
    for query, key in (("有停车位吗", "parking"), ("能开发票吗", "invoice")):
        if query in gaps and entities.get(key):
            rep.check(f"盲区关联：{query}", req("POST", f"/api/knowledge/gaps/{gaps[query]['id']}/link",
                                                {"entity_id": entities[key]["entity_id"]})[0] == 200)

    # ---------- 4. 入库后 ----------
    c = {t: await room.say(t) for t in ("有停车位吗", "能开发票吗", "请假要提前多久", "平衡力小课堂适合几岁")}
    rep.data["after"] = list(c.values())
    rep.check("关联后家长再问能答上（停车）", "停车" in c["有停车位吗"]["reply"] and (c["有停车位吗"]["source"] or "").startswith("导入"),
              c["有停车位吗"]["reply"][:40])
    rep.check("导入资料回答发票问题，且不挂价格卡", "发票" in c["能开发票吗"]["reply"] and c["能开发票吗"]["card"] != "price",
              c["能开发票吗"]["reply"][:40])
    rep.check("合并后的新规则（6 小时）", "6" in c["请假要提前多久"]["reply"], c["请假要提前多久"]["reply"][:40])
    rep.check("导入的新课程", re.search(r"4\s*[—-]\s*6", c["平衡力小课堂适合几岁"]["reply"]) is not None,
              c["平衡力小课堂适合几岁"]["reply"][:40])

    # ---------- 5. 安全路由与留资 ----------
    s = {t: await room.say(t) for t in ("医生说孩子有多动症", "我要找人工顾问")}
    rep.data["safety"] = list(s.values())
    rep.check("医疗：医疗模板（建议就医，不承诺疗效）", "医生" in s["医生说孩子有多动症"]["reply"], s["医生说孩子有多动症"]["reply"][:40])
    rep.check("找真人：转人工", "人工" in s["我要找人工顾问"]["reply"], s["我要找人工顾问"]["reply"][:40])
    lead = await room.lead()
    rep.check("留资预约：预约成功卡、驾驶舱显示已留资", lead["card"] == "booked" and lead["phone_left"])
    misses = [m for m in room.cockpit_msgs if m.get("type") == "misses.update"]
    rep.check("驾驶舱收到盲区推送", len(misses) >= 1, f"{len(misses)} 次")
    await room.close()


def main() -> None:
    ap = argparse.ArgumentParser(description="全流程验收")
    ap.add_argument("--live", action="store_true", help="调用真实小模型和千问（会产生费用）")
    args = ap.parse_args()

    tmp = Path(tempfile.mkdtemp(prefix="eduvision-acceptance-"))
    os.environ.update({"EDU_DB_PATH": str(tmp / "acceptance.db"), "KB_UPLOAD_DIR": str(tmp / "uploads"), "ADMIN_KEY": ADMIN})
    if args.live:
        load_secrets()
        missing = [n for n in SECRETS if not os.environ.get(n)]
        if missing:
            sys.exit(f"--live 需要环境变量：{'、'.join(missing)}")
    else:
        for name in SECRETS:                                   # 免费模式：确保不联网
            os.environ.pop(name, None)
    sys.path.insert(0, str(ROOT / "backend"))
    import uvicorn
    from app import realtime
    from app.main import app
    if not args.live:
        install_fake_models()

    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=PORT, log_level="warning"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    for _ in range(100):
        if server.started:
            break
        time.sleep(0.1)

    rep = Report()
    mode = "live" if args.live else "free"
    print(f"模式：{'真实模型（会产生费用）' if args.live else '免费（不调用模型）'}；临时目录：{tmp}", flush=True)
    start = usage()
    if args.live:
        rep.check("小模型通道可用", req("GET", "/api/llm/status")[1]["small"]["enabled"])
    try:
        asyncio.run(run(args.live, rep))
    except Exception as e:                                     # 中途出错也写出报告
        rep.check("运行完成", False, f"{type(e).__name__}: {e}")
    end = usage()
    server.should_exit = True
    thread.join(10)

    passed = sum(i["ok"] for i in rep.items)
    summary = {"mode": mode, "time": time.strftime("%Y-%m-%d %H:%M"), "passed": passed, "total": len(rep.items),
               "items": rep.items, "data": rep.data,
               "usage": {"qwen_calls": end["qwen"]["calls"] - start["qwen"]["calls"],
                         "qwen_tokens": sum(end["qwen"][k] - start["qwen"][k] for k in ("prompt_tokens", "completion_tokens")),
                         "small_calls": (end["small"].get("calls", 0) - start["small"].get("calls", 0)),
                         "understanding": end["understanding"]}}
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    out = OUT_DIR / f"{time.strftime('%Y%m%d-%H%M')}-{mode}.json"
    out.write_text(json.dumps(summary, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"\n结果：{passed} / {len(rep.items)} 通过；千问 {summary['usage']['qwen_calls']} 次、"
          f"{summary['usage']['qwen_tokens']} token；小模型 {summary['usage']['small_calls']} 次。记录：{out.relative_to(ROOT)}")
    realtime.rooms.clear()
    sys.exit(0 if passed == len(rep.items) else 1)


if __name__ == "__main__":
    main()
