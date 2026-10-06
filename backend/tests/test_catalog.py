"""演示数据统一为澄星：卡片数据（/api/catalog 与离线快照）、价格计算、留资时间偏好、文案与知识库一致。不联网。"""
import json
import re

import pytest
from fastapi.testclient import TestClient

from app import brain, engine
from app.main import app
from app.services import catalog
from app.services import storage_service as st
from app.understanding import Understanding

DEMO = st.DEMO_DIR
KB = json.loads((DEMO / "knowledge-base.json").read_text(encoding="utf-8"))
KB_TEXT = json.dumps(KB, ensure_ascii=False)
DEMO_TEXTS = {name: (DEMO / name).read_text(encoding="utf-8")
              for name in ("chat-script.json", "leads.json", "lead-details.json", "catalog.json")}


@pytest.fixture()
def fresh_db(tmp_path, monkeypatch):
    monkeypatch.setenv("EDU_DB_PATH", str(tmp_path / "kb.db"))
    st.init_db()


def test_snapshot_is_up_to_date(fresh_db):
    snapshot = json.loads(DEMO_TEXTS["catalog.json"])
    assert catalog.build_catalog() == snapshot, "快照已过期：运行 backend/.venv/Scripts/python scripts/build_catalog.py"


def test_api_matches_snapshot():
    assert TestClient(app).get("/api/catalog").json() == json.loads(DEMO_TEXTS["catalog.json"])


def test_featured_coach_and_course_come_from_kb(fresh_db):
    c = catalog.build_catalog()
    t002 = next(t for t in KB["teachers"] if t["id"] == "T002")
    c03 = next(x for x in KB["courses"] if x["code"] == "C03")
    assert (c["coach"]["name"], c["coach"]["title"], c["coach"]["years"]) == (t002["name"], t002["role"], t002["years"])
    assert c["coach"]["certs"] == t002["qualifications"].split("、")
    assert (c["course"]["name"], c["course"]["ages"], c["course"]["classSize"]) == (c03["name"], c03["age"], c03["class_size"])
    assert c["brand"]["name"] == KB["institution"]["name"] and c["brand"]["slogan"] == KB["institution"]["slogan"]
    assert [x["code"] for x in c["courses"]] == [x["code"] for x in KB["courses"]]


def test_price_card_matches_kb_and_is_computed_by_code(fresh_db):
    p = catalog.build_catalog()["pricing"]
    assert p["unitPriceFen"] == 23800                                   # 238 元/次
    assert p["packages"] == [
        {"sessions": 12, "totalFen": 268000, "perSessionFen": 22333},  # 2,680 元 ÷ 12
        {"sessions": 24, "totalFen": 498000, "perSessionFen": 20750},
        {"sessions": 48, "totalFen": 928000, "perSessionFen": 19333},
    ]
    assert p["promotions"] and all(rule in KB["pricing"]["promotions"] for rule in p["promotions"])   # 原文展示


def test_trial_wording_comes_from_kb(fresh_db):
    trial = catalog.build_catalog()["trial"]
    assert trial["price"] == 9.9
    for phrase in ("9.9 元体验课", "45—60 分钟", "首次到店的新学员", "每人限购 1 次", "新生体能与专注力测评", "活动期间免费"):
        assert phrase in KB_TEXT


def test_lead_accepts_time_preference_only():
    assert engine.valid_lead("138****0000", "周六上午")
    assert not engine.valid_lead("138****0000", "周六 10:00")          # 不再接受具体时段
    assert not engine.valid_lead("13800000000", "周六上午")             # 完整号码不接受


LEGACY = ("林老师", "专注力体能成长课", "专注力体能课", "EduVision · 青少年", "青少年体能与专注力成长中心", "竞赛班",
          "分级测试", "幼小体态课", "周六 10:00", "大多能明显改善", "少量名额", "各剩 2 个名额", "本月早鸟立减")


@pytest.mark.parametrize("name", ["chat-script.json", "leads.json", "lead-details.json", "catalog.json"])
def test_demo_texts_have_no_legacy_data(name):
    text = DEMO_TEXTS[name]
    assert not [w for w in LEGACY if w in text]


@pytest.mark.parametrize("name", ["chat-script.json", "leads.json", "lead-details.json"])
def test_demo_texts_only_mention_trial_price(name):
    assert set(re.findall(r"\d[\d,.]*\s*元", DEMO_TEXTS[name])) <= {"9.9 元"}


def test_consult_prompt_uses_chengxing():
    understanding = Understanding.model_validate(
        {"v": 1, "i": "course", "i2": None, "q": "advice", "u": 1, "t": "neutral", "s": [], "r": [], "h": False})
    system = brain._consult_messages(engine.Session("TEST"), understanding)[0]["content"]
    assert "澄星青少年成长中心" in system and "专注力成长训练" in system and "林若溪" in system
    assert not [w for w in LEGACY if w in system]
    assert set(re.findall(r"\d[\d,.]*\s*元", system)) <= {"9.9 元"}  # 提示词里不放价格，价格只由价格卡给出
