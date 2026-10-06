"""数据脚本的公共部分：路径、JSONL 读写、调用老师模型、累计 token 上限。

所有数据脚本都用后端的虚拟环境运行（在 newhackersong/ 目录下）：
    backend/.venv/Scripts/python scripts/dataset/<脚本>.py ...
模型调用经后端的统一网关（backend/app/core/llm_gateway.py），不直接导入模型 SDK。
"""
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))
sys.stdout.reconfigure(encoding="utf-8")
sys.stderr.reconfigure(encoding="utf-8")

from app.core.llm_gateway import Gateway, LLMUnavailable, TaskType  # noqa: E402
from app.understanding import SYSTEM_PROMPT, Understanding  # noqa: E402

DATA = ROOT / "data"
DEMO = DATA / "demo"
LEDGER = DATA / "usage-ledger.json"                         # 数据脚本累计用量（跨多次运行）
TOKEN_CAP = int(os.environ.get("DATA_TOKEN_CAP", "5100000"))   # 2026-10-06 用户批准：500 万 + 测试集造句 10 万  # 数据脚本累计 token 上限，超过即停止


class BudgetExceeded(Exception):
    """数据脚本累计用量超过 DATA_TOKEN_CAP。"""


def read_jsonl(path: Path) -> list[dict]:
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def write_jsonl(path: Path, rows) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")


def append_jsonl(path: Path, rows) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")


def progress(text: str) -> None:
    print(text, file=sys.stderr, flush=True)


# ---------- 用量账本 ----------
def ledger() -> dict:
    if LEDGER.exists():
        return json.loads(LEDGER.read_text(encoding="utf-8"))
    return {"total_tokens": 0, "by_task": {}}


def _record(task: TaskType, prompt: int, completion: int) -> None:
    led = ledger()
    led["total_tokens"] += prompt + completion
    t = led["by_task"].get(task.value)
    if not isinstance(t, dict):                              # 兼容旧格式（只有总数）
        t = {"tokens": t or 0, "calls": 0, "prompt": 0, "completion": 0}
    t["tokens"] += prompt + completion
    t["calls"] += 1
    t["prompt"] += prompt
    t["completion"] += completion
    led["by_task"][task.value] = t
    LEDGER.parent.mkdir(parents=True, exist_ok=True)
    LEDGER.write_text(json.dumps(led, ensure_ascii=False, indent=2), encoding="utf-8")


# ---------- 老师模型 ----------
_gateway: Gateway | None = None


def gateway() -> Gateway:
    """数据脚本自己的网关实例：不受线上每日额度限制，改由累计上限 TOKEN_CAP 控制。测试时可替换 client。"""
    global _gateway
    if _gateway is None:
        _gateway = Gateway()
        _gateway.daily_budget = 10**12
    return _gateway


async def ask(task: TaskType, messages: list[dict]) -> str:
    if ledger()["total_tokens"] >= TOKEN_CAP:
        raise BudgetExceeded(f"数据脚本累计用量已达上限 {TOKEN_CAP} token（可通过环境变量 DATA_TOKEN_CAP 调整）")
    gw = gateway()
    p0, c0 = gw.usage["prompt_tokens"], gw.usage["completion_tokens"]
    out = await gw.complete(task, messages)
    _record(task, gw.usage["prompt_tokens"] - p0, gw.usage["completion_tokens"] - c0)
    return out


def extract_json(text: str):
    """取出模型输出中的第一个 JSON 数组或对象（兼容 ``` 代码块）。"""
    starts = [i for i in (text.find("["), text.find("{")) if i != -1]
    if not starts:
        raise ValueError("输出中没有 JSON")
    start = min(starts)
    end = text.rfind("]" if text[start] == "[" else "}")
    return json.loads(text[start:end + 1])


# ---------- 标注结果的规范序列化（与 docs/labeling-guide.md 一致：键顺序固定，槽位只写有值的项） ----------
def canonical(u: Understanding) -> dict:
    sl = {k: v for k, v in u.sl.model_dump().items() if v not in (None, [], "")}
    out = {"v": 1, "i": u.i, "i2": u.i2, "q": u.q, "u": u.u, "t": u.t, "s": list(u.s)}
    if sl:
        out["sl"] = sl
    out.update({"r": list(u.r), "h": u.h})
    return out


def label_text(label: dict) -> str:
    return json.dumps(label, ensure_ascii=False, separators=(",", ":"))


__all__ = [
    "ROOT", "DATA", "DEMO", "SYSTEM_PROMPT", "Understanding", "TaskType", "LLMUnavailable", "BudgetExceeded",
    "read_jsonl", "write_jsonl", "append_jsonl", "progress", "ledger", "gateway", "ask", "extract_json",
    "canonical", "label_text",
]
