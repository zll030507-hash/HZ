"""资料内容规则：管理接口（拒绝保存）和导入审核（标出问题）共用同一套，保证两边口径一致。

- 价格只能填在价格字段 attrs.pricing（以分为单位的正整数）；文字里不能写金额（9.9 元体验课除外）
"""
import re

AMOUNT = re.compile(r"(\d[\d,.]*)\s*元")
TEXT_FIELDS = ("name", "title", "target_ages", "pedagogy_highlight", "body")


def _not_positive_int(value) -> bool:
    return not isinstance(value, int) or isinstance(value, bool) or value <= 0


def pricing_problem(attrs: dict | None) -> str | None:
    """attrs.pricing：集体课 {unitPriceFen, packages: [{sessions, priceFen}]}，私教 {private: [...]}。没问题返回 None。"""
    pricing = (attrs or {}).get("pricing")
    if pricing is None:
        return None
    if not isinstance(pricing, dict):
        return "pricing 格式不对"
    if "unitPriceFen" in pricing or "packages" in pricing:
        if _not_positive_int(pricing.get("unitPriceFen")):
            return "单次价 必须是正整数（以分为单位）"
        packages = pricing.get("packages")
        if not isinstance(packages, list) or not packages:
            return "至少要有一个课包"
        for p in packages:
            for key, label in (("sessions", "课包次数"), ("priceFen", "课包价")):
                if not isinstance(p, dict) or _not_positive_int(p.get(key)):
                    return f"{label} 必须是正整数（以分为单位）"
    private = pricing.get("private", [])
    if not isinstance(private, list):
        return "私教价格格式不对"
    for p in private:
        for key, label in (("minutes", "私教时长"), ("unitPriceFen", "私教单次价"), ("cardSessions", "次卡次数"),
                           ("cardPriceFen", "次卡价")):
            if not isinstance(p, dict) or _not_positive_int(p.get(key)):
                return f"{label} 必须是正整数（以分为单位）"
    return None


def amounts_in_text(fields: dict) -> list[str]:
    """文字字段和触发词里出现的金额（9.9 元体验课除外）。"""
    texts = [str(fields.get(k) or "") for k in TEXT_FIELDS]
    for key in ("tags", "questions", "admin_questions"):
        texts += [str(t) for t in fields.get(key) or []]
    return [a for text in texts for a in AMOUNT.findall(text) if a != "9.9"]
