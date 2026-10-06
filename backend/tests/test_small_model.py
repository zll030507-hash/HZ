"""小模型通道与降级顺序：小模型 → 千问 API → 关键词规则。全部使用假模型，不联网、不产生费用。"""
import asyncio
import json
from types import SimpleNamespace

import pytest

from app import understanding
from app.core.llm_gateway import LLMUnavailable, gateway
from app.understanding import SMALL_SYSTEM_PROMPT, STATS, understand

GOOD = json.dumps({"v": 1, "i": "price", "i2": None, "q": "fact", "u": 1, "t": "neutral", "s": ["asked_price"],
                   "r": [], "h": False}, ensure_ascii=False)
API_GOOD = json.dumps({"v": 1, "i": "pain", "i2": None, "q": "statement", "u": 1, "t": "anxious", "s": [],
                       "r": [], "h": False}, ensure_ascii=False)


class Fake:
    """假的 OpenAI 兼容客户端：按顺序返回输出；输出可以是字符串、异常，或"慢"（模拟超时）。"""

    def __init__(self, *outputs):
        self.outputs = list(outputs)
        self.calls = []
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self.create))

    async def create(self, **kwargs):
        self.calls.append(kwargs)
        out = self.outputs.pop(0) if len(self.outputs) > 1 else self.outputs[0]
        if isinstance(out, Exception):
            raise out
        if out == "SLOW":
            await asyncio.sleep(5)
        return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=out))],
                               usage=SimpleNamespace(prompt_tokens=100, completion_tokens=40))


@pytest.fixture
def models(monkeypatch):
    def install(small=None, api=None):
        if small is not None:
            monkeypatch.setattr(gateway, "small_client", small)
        if api is not None:
            monkeypatch.setattr(gateway, "client", api)
            monkeypatch.setattr(gateway, "daily_budget", 10_000_000)
        monkeypatch.setattr(gateway, "small_timeout", 0.2)
        for k in STATS:
            monkeypatch.setitem(STATS, k, 0)
    return install


def test_small_model_first(models):
    small, api = Fake("<think>\n\n</think>\n\n" + GOOD), Fake(API_GOOD)
    models(small, api)
    u, calls = asyncio.run(understand("（欢迎语）", "一节课多少钱"))
    assert u.i == "price" and calls == 0 and not api.calls          # 小模型成功：不调用千问、不占调用上限
    sent = small.calls[0]
    assert sent["messages"][0]["content"] == SMALL_SYSTEM_PROMPT     # 与训练时相同的短提示词
    assert sent["temperature"] == 0.0 and sent["extra_body"]["chat_template_kwargs"]["enable_thinking"] is False
    assert STATS["small_strict"] == 1 and STATS["small_fallback"] == 0
    assert gateway.small_usage["calls"] == 1 and gateway.usage["calls"] == 0


@pytest.mark.parametrize("bad", ["SLOW", ConnectionError("隧道断了"), "完全不是 JSON"])
def test_fallback_to_api(models, bad):
    """小模型超时 / 连不上 / 输出不合规：退回千问，结果来自千问。"""
    small, api = Fake(bad), Fake(API_GOOD)
    models(small, api)
    u, calls = asyncio.run(understand("x", "孩子上课坐不住"))
    assert u.i == "pain" and calls == 1 and len(api.calls) == 1
    assert STATS["small_fallback"] == 1


def test_fallback_to_keywords_when_both_down(models, monkeypatch):
    """小模型和千问都不可用：抛 LLMUnavailable，brain 改用关键词规则（见 test_llm.py 的离线兜底测试）。"""
    models(Fake(ConnectionError("隧道断了")))
    monkeypatch.setattr(gateway, "client", None)
    with pytest.raises(LLMUnavailable):
        asyncio.run(understand("x", "一节课多少钱"))


def test_small_breaker_skips_waiting(models):
    """连续失败 3 次后熔断：之后直接走千问，不再每句都等小模型超时。"""
    small, api = Fake("SLOW"), Fake(API_GOOD)
    models(small, api)
    for _ in range(3):
        asyncio.run(understand("x", "y"))
    assert len(small.calls) == 3 and not gateway.small_ready()
    asyncio.run(understand("x", "y"))
    assert len(small.calls) == 3 and len(api.calls) == 4               # 熔断期间不再调用小模型
    assert gateway.status()["small"]["reason"] == "熔断中"


def test_not_configured_uses_api_directly(models):
    api = Fake(API_GOOD)
    models(api=api)
    u, calls = asyncio.run(understand("x", "y"))
    assert u.i == "pain" and calls == 1 and STATS["small_fallback"] == 0
    status = gateway.status()["small"]
    assert status["enabled"] is False and status["reason"] == "未配置小模型" and "url" not in status


def test_small_prompt_matches_training_data():
    """小模型的提示词必须与训练数据完全一致，否则效果会下降。"""
    import sys
    from pathlib import Path
    sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts" / "dataset"))
    from split import TRAIN_SYSTEM
    assert understanding.SMALL_SYSTEM_PROMPT == TRAIN_SYSTEM
