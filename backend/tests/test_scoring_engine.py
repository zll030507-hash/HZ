"""计分规则与剧本引擎（纯数据处理，不涉及网络）。"""
import itertools

from app import engine
from app.scoring import BASE, bant_of, grade_of, score_of


def test_base_without_signals():
    assert bant_of(set()) == BASE
    assert score_of(BASE) == 40 and grade_of(40) == "C"


def test_signal_order_does_not_matter():
    signals = ["need_strong", "profiled", "viewed_plan", "asked_price", "asked_time", "booked"]
    results = {tuple(bant_of(set(p[:k])).items()) for p in itertools.permutations(signals) for k in [len(signals)]}
    assert len(results) == 1


def test_rounding_matches_js_math_round():
    assert score_of({"budget": 70, "authority": 90, "need": 95, "timeline": 75}) == 83   # 82.5 → 83
    assert score_of({"budget": 35, "authority": 60, "need": 30, "timeline": 25}) == 38   # 37.5 → 38


def test_grade_thresholds():
    assert [grade_of(s) for s in (80, 79, 60, 59)] == ["A", "B", "B", "C"]


def test_chip_and_keyword_lookup():
    assert engine.find_chip("7～8 岁")["next"] == "plan"
    assert engine.find_chip("不存在的气泡") is None
    assert engine.match_text("一节课多少钱") == "price"
    assert engine.match_text("有停车位吗") == "fallback"


def test_masked_phone_only():
    assert engine.valid_lead("138****0000", "周六上午")
    assert not engine.valid_lead("13800000000", "周六上午")      # 完整号码不接受
    assert not engine.valid_lead("138****0000", "周六 10:00")      # 只接受时间偏好，不接受具体时段


def test_main_path_raises_grade_from_c_to_a():
    s = engine.Session("TEST")
    s.welcome()
    path = [("孩子上课总坐不住", "focus_pain", None), ("7～8 岁", "plan", {"age": "7～8 岁"}),
            ("价格怎么算", "price", None), ("上课时间", "schedule", None), ("已提交", "booked", None)]
    grades = []
    for text, node, chip_set in path:
        s.parent_says(text)
        s.advisor_says(node)
        s.apply(node, chip_set)
        grades.append(s.lead()["grade"])
    lead, detail = s.lead(), s.detail()
    assert grades[0] == "C" and grades[-1] == "A"
    assert lead["title"] == "7～8 岁 · 专注力" and lead["phoneLeft"] and lead["stage"] == "已预约体验"
    assert all(detail["slots"].values())
    assert detail["playbook"]["verdict"].startswith("已预约体验课")
    assert len(detail["conversation"]) == 11                      # 欢迎语 + 5 轮 × 2
    assert s.stats == {"visits": 1, "dialogs": 1, "plans": 1, "phones": 1, "bookings": 1}


def test_stats_count_once_per_session():
    s = engine.Session("TEST")
    for _ in range(3):
        s.parent_says("x")
        s.apply("plan")
    assert s.stats == {"visits": 1, "dialogs": 1, "plans": 1}
