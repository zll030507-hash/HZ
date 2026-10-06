"""数据脚本测试：使用假的老师模型，不联网、不花钱；用量账本写到临时目录。

运行（在 newhackersong/ 目录下）：backend/.venv/Scripts/python -m pytest scripts/dataset/tests -q
"""
import json
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import common  # noqa: E402


class FakeCompletions:
    """依次返回预设输出；输出可以是字符串，也可以是根据请求生成输出的函数。"""

    def __init__(self, outputs):
        self.outputs = list(outputs)
        self.calls = []

    async def create(self, **kwargs):
        self.calls.append(kwargs)
        out = self.outputs.pop(0) if len(self.outputs) > 1 else self.outputs[0]
        if callable(out):
            out = out(kwargs)
        return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=out))],
                               usage=SimpleNamespace(prompt_tokens=100, completion_tokens=50))


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    monkeypatch.setattr(common, "LEDGER", tmp_path / "ledger.json")
    monkeypatch.setattr(common, "TOKEN_CAP", 10**9)
    gw = common.gateway()
    monkeypatch.setattr(gw, "client", None)
    monkeypatch.setattr(gw, "failures", 0)
    monkeypatch.setattr(gw, "open_until", 0.0)


@pytest.fixture
def fake_teacher(monkeypatch):
    def install(*outputs):
        completions = FakeCompletions(outputs)
        monkeypatch.setattr(common.gateway(), "client", SimpleNamespace(chat=SimpleNamespace(completions=completions)))
        return completions
    return install


def label(**kw):
    base = {"v": 1, "i": "pain", "i2": None, "q": "statement", "u": 1, "t": "neutral", "s": [], "r": [], "h": False}
    return {**base, **kw}


def dumps(x):
    return json.dumps(x, ensure_ascii=False)
