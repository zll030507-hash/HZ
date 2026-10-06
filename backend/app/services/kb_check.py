"""换版检查：用新的知识库 / 触发词 / 编号登记表文件预演一次导入，和当前数据库比较，不写数据库。
命令行入口 scripts/check_kb.py；换版步骤见 docs/knowledge-db.md 第六节。

错误（会导致启动失败或答错，必须先处理）：
- 触发词引用了新版里不存在的编号（导入会失败、后端起不来）
- 知识库文件无法解析
警告（建议处理）：
- 同一个编号前后名称不同（可能错位：触发词、评测集会指到另一条资料）
- 新出现、还没登记的问答 / 校区编号
- 方案卡配置的课程 / 老师在新版里没有或没有价格（会自动改用第一门有价格的课程）
- 后台改过的资料在新版文件里被删掉了（会保留，需人工决定）
- 新版编号和后台新增的资料重复（文件里的这条会被跳过）
- 剧本、预置线索里出现了新版已经没有的老师 / 课程 / 校区名
"""
import json
from pathlib import Path

from . import catalog, kb_import
from . import storage_service as st

DEMO_TEXT_FILES = ("chat-script.json", "leads.json", "lead-details.json")
COMPARED = ("category", "name", "title", "target_ages", "body", "attrs", "visibility", "questions")


def _current() -> dict[str, dict]:
    """数据库里现有的资料（按编号）。数据库不存在时为空。只读，不触发同步。"""
    if not st.db_path().exists():
        return {}
    with st.connect() as conn:
        columns = {r[1] for r in conn.execute("PRAGMA table_info(entities)")}
        rows = conn.execute("SELECT * FROM entities WHERE code IS NOT NULL").fetchall()
    out = {}
    for r in rows:
        d = dict(r)
        for key in ("tags", "questions", "attrs"):
            d[key] = json.loads(d[key])
        if "origin" not in columns:                       # 版本 6 之前的库没有来源字段，都算来自文件
            d["origin"] = "file"
        out[d["code"]] = d
    return out


def check(kb_path: Path | None = None, triggers_path: Path | None = None, codes_path: Path | None = None) -> dict:
    kb_path, triggers_path, codes_path = (p or d for p, d in zip((kb_path, triggers_path, codes_path), st.DEMO_FILES))
    errors, warnings = [], []
    try:
        kb = json.loads(Path(kb_path).read_text(encoding="utf-8"))
        triggers = json.loads(Path(triggers_path).read_text(encoding="utf-8"))["triggers"]
        codes = json.loads(Path(codes_path).read_text(encoding="utf-8"))
        bare = kb_import.build_entities(kb, None, codes)
    except Exception as e:  # noqa: BLE001  任何解析错误都如实报告
        return {"ok": False, "errors": [f"知识库文件无法解析：{type(e).__name__}: {e}"], "warnings": []}

    new = {e.code: e for e in bare}
    missing_trigger_codes = sorted(set(triggers) - set(new))
    if missing_trigger_codes:
        errors.append(f"触发词引用了新版里不存在的编号（不处理后端会起不来）：{missing_trigger_codes}")
    usable = {k: v for k, v in triggers.items() if k in new}
    new = {e.code: e for e in kb_import.build_entities(kb, usable, codes)}

    old = _current()
    added = sorted(set(new) - set(old))
    removed = sorted(c for c, r in old.items() if c not in new and r.get("file_path") == kb_import.KB_FILE)
    changed, renamed = [], []
    for code in sorted(set(new) & set(old)):
        o, n = old[code], new[code].model_dump()
        fields = [f for f in COMPARED if o.get(f) != n.get(f)]
        if fields:
            changed.append({"code": code, "fields": fields, "origin": o.get("origin", "file")})
        if o["name"] != n["name"]:
            renamed.append(f"{code}：{o['name']} → {n['name']}")
    if renamed:
        warnings.append(f"同一个编号前后名称不同，请确认不是错位（触发词、评测集会指到这条资料）：{renamed}")

    unregistered = sorted(c for c in new if kb_import.UNREGISTERED.match(c))
    if unregistered:
        warnings.append(f"新出现、还没登记的编号，请登记到 data/demo/kb-codes.json："
                        f"{[f'{c}（{new[c].name}）' for c in unregistered]}")

    cfg = catalog.load_config()["featured"]
    course, coach = new.get(cfg["course"]), new.get(cfg["coach"])
    if course is None or not course.attrs.get("pricing", {}).get("unitPriceFen"):
        warnings.append(f"方案卡配置的课程 {cfg['course']} 在新版里没有或没有价格，会自动改用第一门有价格的课程；"
                        f"请修改 data/demo/catalog-config.json")
    if coach is None:
        warnings.append(f"方案卡配置的老师 {cfg['coach']} 在新版里没有，会自动改用第一位老师；请修改 catalog-config.json")

    kept = [c for c in removed if old[c].get("origin") == "admin_edited"]
    if kept:
        warnings.append(f"后台改过的资料在新版文件里被删掉了，同步时会保留，请人工决定是否下架：{kept}")
    conflicts = [c for c in new if c in old and old[c].get("origin") == "admin_new"]
    if conflicts:
        warnings.append(f"新版编号和后台新增的资料重复，文件里的这几条会被跳过：{conflicts}")

    new_names = {e.name for e in new.values()}
    gone = {r["name"] for r in old.values() if r["category"] in ("coach", "course", "campus")} - new_names
    stale = {}
    for name in DEMO_TEXT_FILES:
        text = (st.DEMO_DIR / name).read_text(encoding="utf-8")
        hits = sorted(n for n in gone if n in text)
        if hits:
            stale[name] = hits
    if stale:
        warnings.append(f"剧本 / 预置线索里出现了新版已经没有的名称，请修改：{stale}")

    return {"ok": not errors, "errors": errors, "warnings": warnings,
            "summary": {"total": len(new), "added": added,
                        "removed": {"delete": [c for c in removed if c not in kept], "keep": kept},
                        "changed": changed, "unregistered": unregistered}}
