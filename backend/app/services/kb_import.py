"""澄星知识库（data/demo/knowledge-base.json）→ 知识库实体。规则见 docs/knowledge-db.md 第六节。

- 导入：机构概况与校区、老师、课程、请假 / 退费 / 有效期规则、常见问答
- 价格（课包、加购、优惠）解析为以分为单位的整数放进 attrs，由代码计算，不进入检索切片
- 不导入：排课接口规格、意图路由、回答规则、话术模板（内部技术内容，不能给家长看）；
  意图路由里的示例问法只用作对应条目的"常见问法"
- 答案里提到接口、数据库等内部信息的问答，原文保留，但设为仅内部可见（知识库自身禁止向家长输出内部字段和接口）
- 触发词（data/demo/kb-triggers.json）并入对应资料的常见问法；知识库原文件保持不变
- 编号：老师、课程用知识库自带的编号；问答、校区按原文查编号登记表（data/demo/kb-codes.json），
  换版时调换顺序也不会错位；登记表里没有的，按原文生成固定编号（如 F-1A2B3C），换版检查命令会提醒登记
"""
import hashlib
import re

from ..schemas.knowledge import EntityIn

KB_FILE = "data/demo/knowledge-base.json"
INTERNAL_WORDS = ("接口", "数据库", "字段")
YUAN = re.compile(r"([\d,]+(?:\.\d+)?)\s*元")
PRIVATE = re.compile(r"(C\d+)\s*一对一私教·(\d+)\s*分钟：([\d,]+)\s*元/次；(\d+)\s*次卡\s*([\d,]+)\s*元")
UNREGISTERED = re.compile(r"^(F|CAMPUS)-[0-9A-F]{6}$")    # 登记表里没有、按原文生成的编号

# 意图路由的示例问法 → 对应条目的业务编号。没有唯一对应条目的示例（如"羽毛球老师是谁""几岁能学"）不使用
EXAMPLE_TARGET = {
    "你们是什么机构": "ORG", "有哪些荣誉": "ORG", "有哪些校区": "ORG", "地址在哪": "ORG",
    "张晓峰教什么": "T001", "专注力课学什么": "C03",
    "怎么试听": "F04", "9.9 体验课怎么约": "F04",
    "怎么请假": "P-ATT", "能不能退款": "P-REF",
}


def _fen(text: str) -> int:
    """"1,880 元" → 188000。"""
    m = YUAN.search(text)
    if not m:
        raise ValueError(f"无法解析价格：{text}")
    return round(float(m.group(1).replace(",", "")) * 100)


def _sentence(text: str) -> str:
    return text if text.endswith(("。", "！", "？")) else text + "。"


def _pricing(plan: dict) -> dict:
    return {"unitPriceFen": _fen(plan["unit"]),
            "packages": [{"sessions": int(k.split()[0]), "priceFen": _fen(v)} for k, v in plan["packages"].items()]}


def _code(registry: dict | None, section: str, key: str, prefix: str, index: int, fmt: str) -> str:
    """登记表里有就用登记的编号；没有登记表时按顺序编号（旧规则）；登记表里没有的按原文生成固定编号。"""
    if registry is None:
        return fmt.format(prefix=prefix, i=index)
    return registry.get(section, {}).get(key) or f"{prefix}-{hashlib.sha1(key.encode('utf-8')).hexdigest()[:6].upper()}"


def build_entities(kb: dict, triggers: dict[str, list[str]] | None = None,
                   codes: dict | None = None) -> list[EntityIn]:
    """triggers：资料编号 → 触发词（data/demo/kb-triggers.json），并入该资料的常见问法；编号必须存在。
    codes：编号登记表（data/demo/kb-codes.json），{"faqs": {问题原文: 编号}, "campuses": {校区名: 编号}}。"""
    items = _build(kb, codes)
    triggers = triggers or {}
    unknown = set(triggers) - {e.code for e in items}
    if unknown:
        raise ValueError(f"触发词文件中有知识库里不存在的编号：{sorted(unknown)}")
    return [EntityIn(**{**e.model_dump(), "questions": list(dict.fromkeys([*e.questions, *triggers[e.code]]))})
            if e.code in triggers else e for e in items]          # 重新校验（常见问法最多 20 条）


def _build(kb: dict, codes: dict | None) -> list[EntityIn]:
    examples: dict[str, list[str]] = {}
    for route in kb["intent_routes"]:
        for q in route["examples"]:
            if q in EXAMPLE_TARGET:
                examples.setdefault(EXAMPLE_TARGET[q], []).append(q)

    def entity(code: str, locator: str, questions: list[str] | None = None, **fields) -> EntityIn:
        attrs = {**fields.pop("attrs", {}), "locator": locator}
        return EntityIn(code=code, file_path=KB_FILE, attrs=attrs,
                        questions=[*(questions or []), *examples.get(code, [])], **fields)

    inst = kb["institution"]
    campuses = "；".join(f"{c['name']}：{c['address']}" for c in inst["campuses"])
    items = [entity(
        "ORG", "机构信息", category="org", name=inst["name"], title=inst["positioning"],
        body=f"{_sentence(inst['slogan'])}成立于 {inst['founded']}，位于{inst['city']}。校区：{campuses}。"
             f"{inst['scale']}资质：{'；'.join(inst['credentials'])}。荣誉：{'；'.join(inst['honors'])}。"
             f"合作：{'；'.join(inst['partners'])}。成果：{'；'.join(inst['outcomes'])}。")]

    for i, c in enumerate(inst["campuses"], 1):
        items.append(entity(_code(codes, "campuses", c["name"], "CAMPUS", i, "{prefix}-{i}"), "机构信息·校区",
                            category="campus", name=c["name"],
                            body=f"地址：{c['address']}。"))

    for t in kb["teachers"]:
        items.append(entity(
            t["id"], "师资", questions=[f"{t['name'][0]}老师"], category="coach", name=t["name"], title=t["role"],
            tags=t["focus"].split("、")[:10], target_ages=t["age"], pedagogy_highlight=t["style"],
            body=f"教龄 {t['years']}。资质：{t['qualifications']}。{_sentence(t['experience'])}",
            attrs={"years": t["years"], "qualifications": t["qualifications"]}))

    plans = {p["code"]: p for p in kb["pricing"]["price_plans"]}
    private = {}
    for line in kb["pricing"]["addon_prices"]:
        if m := PRIVATE.search(line):
            private.setdefault(m.group(1), []).append(
                {"minutes": int(m.group(2)), "unitPriceFen": _fen(m.group(3) + " 元"),
                 "cardSessions": int(m.group(4)), "cardPriceFen": _fen(m.group(5) + " 元")})
    for c in kb["courses"]:
        attrs = {"classSize": c["class_size"], "duration": c["duration"], "cycle": c["cycle"]}
        if c["code"] in plans:
            attrs["pricing"] = _pricing(plans[c["code"]])
        if c["code"] in private:
            attrs["pricing"] = {"private": private[c["code"]]}
        items.append(entity(
            c["code"], "课程", category="course", name=c["name"], title=c["goal"], target_ages=c["age"],
            body=f"班型：{c['class_size']}；单次时长：{c['duration']}；周期：{c['cycle']}。"
                 f"训练内容：{c['content']}。适合：{c['suitable']}。", attrs=attrs))

    pricing = kb["pricing"]
    for code, name, key in (("P-ATT", "请假与补课规则", "attendance"), ("P-REF", "退费规则", "refund"),
                            ("P-VAL", "课包有效期", "validity")):
        items.append(entity(code, f"价格与服务·{name}", category="policy", name=name, body="".join(pricing[key])))
    # 价格、加购与优惠：只给代码计算用，不进入家长端检索；正文留空，金额只在 attrs 中
    items.append(entity("PRICING", "价格与服务", category="policy", name="价格与优惠", visibility="internal",
                        attrs={"currency": pricing["currency"], "addonPrices": pricing["addon_prices"],
                               "promotions": pricing["promotions"]}))

    for i, f in enumerate(kb["faqs"], 1):
        internal = any(w in f["answer"] for w in INTERNAL_WORDS)
        items.append(entity(_code(codes, "faqs", f["question"], "F", i, "{prefix}{i:02d}"), f"常见问题·{f['category']}",
                            questions=[f["question"]], category="faq",
                            name=f["question"], title=f["category"], body=f["answer"],
                            visibility="internal" if internal else "public"))
    return items
