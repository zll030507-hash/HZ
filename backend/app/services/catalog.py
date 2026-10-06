"""演示目录：从数据库（澄星知识库）组装家长端卡片需要的数据——品牌、方案卡的老师与课程、体验课、价格明细、时间偏好。

- 价格一律由这里的代码按数据库字段计算（以分为单位），不交给模型；前端只负责显示
- 默认推荐的老师和课程、体验课说法、优惠规则、时间偏好写在 data/demo/catalog-config.json；
  配置的老师 / 课程找不到或已下架时，自动改用第一门有价格的在售课程和第一位在售老师并记录警告，后端不会因此起不来
- 接口 GET /api/catalog 返回本结构（每次都从数据库读，后台改价后立即生效）；
  前端离线兜底用的快照 data/demo/catalog.json 由 scripts/build_catalog.py 生成，测试保证两者一致
"""
import json
import logging

from . import storage_service as st

CONFIG_FILE = st.DEMO_DIR / "catalog-config.json"
log = logging.getLogger("catalog")


def load_config() -> dict:
    return json.loads(CONFIG_FILE.read_text(encoding="utf-8"))


def quote_package(total_fen: int, sessions: int) -> dict:
    """课包价 → 明细。课包价取知识库标价，折合每节由代码计算（四舍五入到分）。"""
    return {"sessions": sessions, "totalFen": total_fen, "perSessionFen": round(total_fen / sessions)}


def _active(code: str):
    entity = st.get_entity_by_code(code)
    return entity if entity and entity.is_active else None


def _first(category: str, check=lambda e: True):
    items = sorted(st.list_entities(category=category, is_active=True, limit=100)[0], key=lambda e: e.code or "")
    return next((e for e in items if check(e)), None)


def _has_price(e) -> bool:
    return bool(e.attrs.get("pricing", {}).get("unitPriceFen")) and bool(e.attrs["pricing"].get("packages"))


def featured() -> tuple:
    """方案卡默认推荐的课程和老师：按配置；找不到、已下架或课程没有价格时，改用第一门有价格的在售课程 / 第一位在售老师。"""
    cfg = load_config()["featured"]
    course = _active(cfg["course"])
    if course is None or not _has_price(course):
        log.warning("配置的方案卡课程 %s 不可用，改用第一门有价格的在售课程", cfg["course"])
        course = _first("course", _has_price)
    coach = _active(cfg["coach"])
    if coach is None:
        log.warning("配置的方案卡老师 %s 不可用，改用第一位在售老师", cfg["coach"])
        coach = _first("coach")
    if course is None or coach is None:
        raise LookupError("知识库中没有可用的课程或老师")
    return course, coach


def build_catalog() -> dict:
    cfg = load_config()
    course, coach = featured()
    org, pricing = st.get_entity_by_code("ORG"), st.get_entity_by_code("PRICING")
    plan = course.attrs["pricing"]
    trial = cfg["trial"]
    promotions = pricing.attrs.get("promotions", []) if pricing else []
    return {
        "note": "由后端根据 data/demo/knowledge-base.json（澄星青少年成长中心，虚构机构）生成，请勿手工修改。",
        "brand": {"name": org.name if org else "机构", "slogan": org.body.split("。")[0] if org else "",
                  "shortName": cfg.get("brandShortName") or (org.name if org else "机构"),   # 家长端顶部显示的简称
                  "poweredBy": "EduVision AI"},
        "coach": {"code": coach.code, "name": coach.name, "initial": coach.name[0],
                  "years": coach.attrs.get("years", ""), "title": coach.title,
                  "certs": [c for c in coach.attrs.get("qualifications", "").split("、") if c]},
        "course": {"code": course.code, "name": course.name, "ages": course.target_ages,
                   "classSize": course.attrs.get("classSize", ""), "duration": course.attrs.get("duration", ""),
                   "highlights": course.title.split("、")},
        "trial": {"price": trial["priceFen"] / 100, **{k: v for k, v in trial.items() if k != "priceFen"}},
        "pricing": {
            "unitPriceFen": plan["unitPriceFen"],
            "packages": [quote_package(p["priceFen"], p["sessions"]) for p in plan["packages"]],
            "promotions": [p for p in promotions if p.startswith(tuple(cfg["promotionPrefixes"]))],
            "footnote": "具体优惠和金额以报名协议及顾问确认为准",
        },
        "timePreferences": cfg["timePreferences"],
        "courses": [{"code": c.code, "name": c.name, "ages": c.target_ages}
                    for c in sorted(st.list_entities(category="course", is_active=True, limit=100)[0],
                                    key=lambda e: e.code or "") if c.code],
    }
