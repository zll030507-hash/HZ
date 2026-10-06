"""所有测试共用：强制断开真实模型，即使本机设置了 DASHSCOPE_API_KEY，测试也不会联网、不会产生费用。
数据库改用临时目录，不碰 data/ 下的真实库（必须在导入 app 之前设置）。"""
import atexit
import os
import shutil
import tempfile

_TMP_DB_DIR = tempfile.mkdtemp(prefix="eduvision-test-")
os.environ["EDU_DB_PATH"] = os.path.join(_TMP_DB_DIR, "edu_business.db")
os.environ["KB_UPLOAD_DIR"] = os.path.join(_TMP_DB_DIR, "kb-uploads")   # 上传文件同样不碰 data/
atexit.register(shutil.rmtree, _TMP_DB_DIR, ignore_errors=True)

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app.core.llm_gateway import gateway  # noqa: E402
from app.main import app  # noqa: E402


@pytest.fixture
def client():
    """所有 WebSocket 连接共用一个事件循环（与线上 uvicorn 一致）。不用 with 时，测试客户端让每个连接各跑一个
    事件循环；后端从家长端的循环往驾驶舱发消息时，如果驾驶舱已经在等消息，唤醒会丢失、测试卡死。"""
    with TestClient(app) as c:
        yield c


@pytest.fixture(autouse=True)
def no_real_llm(monkeypatch):
    monkeypatch.setattr(gateway, "client", None)
    monkeypatch.setattr(gateway, "small_client", None)          # 小模型通道同样断开（即使本机设置了 SMALL_MODEL_URL）
    monkeypatch.setattr(gateway, "small_open_until", 0.0)
    monkeypatch.setattr(gateway, "small_failures", 0)
    monkeypatch.setattr(gateway, "failures", 0)
    monkeypatch.setattr(gateway, "open_until", 0.0)
    monkeypatch.setattr(gateway, "usage", {"calls": 0, "failures": 0, "prompt_tokens": 0, "completion_tokens": 0})
