"""评测指标测试（不联网）。运行（在 newhackersong/ 目录下）：backend/.venv/Scripts/python -m pytest scripts/eval/tests -q"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import metrics  # noqa: E402


def lab(**kw):
    base = {"v": 1, "i": "pain", "i2": None, "q": "statement", "u": 1, "t": "neutral", "s": [], "r": [], "h": False}
    return {**base, **kw}


def test_route_aliases():
    assert metrics.route_of(lab(), lambda d: "medical") == "human"            # 医疗模板算转人工
    assert metrics.route_of(lab(), lambda d: None) == "consult"
    assert metrics.route_of(None, lambda d: "price") is None
    assert metrics.keyword_route("medical") == "human" and metrics.keyword_route("focus_pain") == "consult"


def test_route_metrics_counts_severe_errors():
    m = metrics.route_metrics(["human", "human", "consult", "refuse"], ["human", "consult", "refuse", "refuse"])
    assert m["accuracy"] == 0.5 and m["missed_human"] == 1 and m["wrong_refuse"] == 1 and m["human_recall"] == 0.5


def test_label_metrics_failed_prediction_counts_as_wrong():
    golds = [lab(i="price", h=True, r=["medical"]), lab(i="pain")]
    m = metrics.label_metrics(golds, [None, lab(i="pain")])
    assert m["failed"] == 1 and m["intent"]["accuracy"] == 0.5
    assert m["h"]["recall"] == 0.0 and m["risk"]["medical"]["recall"] == 0.0 and m["exact_match"] == 0.5
