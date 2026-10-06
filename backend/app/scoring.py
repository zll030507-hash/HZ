"""BANT 计分：把对话中出现的信号换算成预算 / 决策权 / 需求 / 时间四项分数。

分数只由这里的规则计算，不交给模型。计算顺序固定：
  ① 提升规则（把某项提升到不低于某值）→ ② 压低规则（压低到不高于某值）→ ③ 系统事件的提升规则
因此结果只取决于出现过哪些信号，与先后顺序无关。系统事件（如已预约）是实际行为，比口头信号更可信，所以最后执行。
信号定义见 docs/labeling-guide.md；综合分、定级与前端 frontend/src/utils/bant.js 保持一致。
"""

AXES = ("budget", "authority", "need", "timeline")

BASE = {"budget": 40, "authority": 50, "need": 40, "timeline": 30}

# ① 提升：模型识别的信号，以及由槽位推出的 profiled、看过方案卡的 viewed_plan
FLOORS: dict[str, dict[str, int]] = {
    "need_strong": {"need": 90},                                    # 明确说出痛点
    "need_medium": {"need": 70},                                    # 主动了解课程
    "profiled": {"authority": 60, "timeline": 40},                  # 说出孩子年龄等具体情况
    "viewed_plan": {"budget": 55, "need": 75},                      # 看过方案卡
    "asked_price": {"budget": 65},                                  # 问过价格
    "asked_time": {"timeline": 70},                                 # 问过上课时间
    "time_soon": {"timeline": 85},                                  # 有近期时间节点
    "decide_self": {"authority": 85},                               # 自己能决定
}

# ② 压低
CAPS: dict[str, dict[str, int]] = {
    "need_weak": {"need": 35},                                      # 随便看看
    "price_objection": {"budget": 45},                              # 嫌贵、比价
    "decide_shared": {"authority": 55},                             # 需要和家人商量
    "decide_proxy": {"authority": 30},                              # 代别人咨询
}

# ③ 系统事件：实际发生的行为
SYSTEM_FLOORS: dict[str, dict[str, int]] = {
    "booked": {"budget": 80, "authority": 90, "timeline": 95},      # 留电并预约体验课
}

# 兼容旧名称：所有"提升"规则
RULES = {**FLOORS, **SYSTEM_FLOORS}


def bant_of(signals: set[str]) -> dict[str, int]:
    bant = dict(BASE)
    for table, pick in ((FLOORS, max), (CAPS, min), (SYSTEM_FLOORS, max)):
        for signal in signals:
            for axis, value in table.get(signal, {}).items():
                bant[axis] = pick(bant[axis], value)
    return bant


def score_of(bant: dict[str, int]) -> int:
    # 与 JS 的 Math.round 一致：.5 向上取整（Python 的 round 是银行家舍入，不能直接用）
    return int(sum(bant[a] for a in AXES) / len(AXES) + 0.5)


def grade_of(score: int) -> str:
    return "A" if score >= 80 else "B" if score >= 60 else "C"
