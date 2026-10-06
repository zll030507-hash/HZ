"""知识库存储：SQLite 是唯一数据源（实体、检索切片、会话记录、盲区问题），设计见 docs/knowledge-db.md。

- 实体和它的检索切片在同一个事务里写入，要么全部成功，要么全部回滚
- 检索切片由名称、头衔、标签、适龄、风格、正文和常见问法组成，价格不进入切片；价格只能按字段读取，由代码计算
- 家长端只能检索到 public 且在售的实体；会话记录和盲区问题写入前先脱敏
- 全部是同步函数；在异步代码里调用时用 asyncio.to_thread，避免卡住 WebSocket
"""
import hashlib
import logging
import json
import math
import os
import re
import sqlite3
import uuid
from contextlib import contextmanager
from datetime import datetime, timedelta
from pathlib import Path
from typing import Iterator

from ..core.privacy import mask_pii
from ..schemas.knowledge import Audience, Citation, Entity, EntityIn, EntityPatch, GapQuery, SearchHit, SearchResult
from . import kb_import

log = logging.getLogger("storage")
ROOT = Path(__file__).resolve().parents[3]
DEMO_DIR = ROOT / "data" / "demo"
DEFAULT_DB = ROOT / "data" / "edu_business.db"          # data/ 已在 .gitignore 中排除
SCHEMA_VERSION = 9
# 演示数据：知识库原件 + 检索触发词 + 编号登记表（问答、校区按原文查编号，换版调换顺序也不会错位）
DEMO_FILES = (DEMO_DIR / "knowledge-base.json", DEMO_DIR / "kb-triggers.json", DEMO_DIR / "kb-codes.json")
# 资料来源：file 来自文件（同步时按文件更新）/ admin_edited 后台改过（内容以后台为准，触发词仍合并文件的）/
# admin_new 后台新增（同步不动）。见 docs/knowledge-db.md 第六节"同步规则"
ORIGINS = ("file", "admin_edited", "admin_new")

PARENT_SIZE = 600            # 父切片：一段完整的内容，组装提示词时使用
CHILD_SIZE = 150             # 子切片：用于检索匹配
TRIGGER_COVERAGE = 0.8      # 不限类别的"整句命中"：触发词至少占家长原话（双字词）的这个比例，见 trigger_match
MISS_THRESHOLD = float(os.getenv("KB_MISS_THRESHOLD", "0.20"))   # 按检索评测 v1 选定（docs/eval-retrieval.md）；改打分方式后要重新评测
SUMMARY_SOURCE = "entities"  # 没有来源文件的实体（手工录入），引用出处记为 entities / 基本资料
LEGACY_DEMO_CODES = ("DEMO-COACH", "DEMO-COURSE")   # 版本 2 中 courses.json 导入的教练和课程，版本 3 起删除

# 理解模块（小模型）的意图 i → 允许检索的资料类别（docs/labeling-guide.md）。
# 价格、时间、困扰类的事实 / 建议型提问也检索（如"买 48 次的有效期多长"被判为价格）：检索切片里没有金额，
# 价格仍只由价格卡给出，具体时段仍以排课为准；接入对话时，检索结果只在分数过阈值时作为补充回答（见 docs/knowledge-db.md）
CATEGORIES_BY_INTENT = {
    "location": ("org", "campus"), "teacher": ("coach", "faq"), "course": ("course", "faq"),
    "policy": ("policy", "faq"), "booking": ("faq",), "effect": ("faq",), "chitchat": ("org", "faq"),
    "price": ("faq", "policy"), "schedule": ("faq", "policy", "course"), "pain": ("course", "faq"),
}

MASKED_PHONE = re.compile(r"^1\d{2}\*{4}\d{4}$")
SENTENCE_END = re.compile(r"(?<=[。！？；!?;\n])")
NOT_WORD = re.compile(r"[\W_]+")                       # 标点、空白；中文属于 \w，会保留
# 检索前的规范化（问题和切片做同样处理）：同义说法统一，去掉不带信息的虚词，减少口语问法被跨词组合拉低分数
SYNONYMS = (("在哪里", "地址"), ("在哪儿", "地址"), ("在哪", "地址"), ("怎么走", "地址"), ("退钱", "退款"),
            ("退费", "退款"), ("试一节", "试听"), ("试一下", "试听"), ("试上", "试听"), ("体验课", "试听"),
            ("教练", "老师"))
FILLERS = re.compile(r"请问|你们|咱们|我们|这边|一下|能不能|可不可以|是不是|有没有|可以|能否|怎么|怎样|如何|什么|哪些|[吗呢吧啊呀哦嘛的]")
NULLABLE = {"trial_price_fen", "original_price_fen", "file_path"}
JSON_FIELDS = ("tags", "questions", "attrs", "file_questions", "admin_questions")
SUMMARY_FIELDS = {"name", "title", "tags", "target_ages", "pedagogy_highlight", "body", "questions", "file_path", "attrs"}
COLUMNS = ("entity_id", "category", "code", "name", "title", "tags", "target_ages", "pedagogy_highlight", "body",
           "questions", "trial_price_fen", "original_price_fen", "attrs", "file_path", "visibility", "is_active",
           "created_at", "updated_at", "origin", "file_questions", "admin_questions")
# 同步时按文件更新的内容字段（EntityIn 中除业务编号外的全部字段；常见问法另行合并）
FILE_CONTENT_FIELDS = ("category", "name", "title", "tags", "target_ages", "pedagogy_highlight", "body",
                       "trial_price_fen", "original_price_fen", "attrs", "file_path", "visibility")

SCHEMA = """
CREATE TABLE IF NOT EXISTS entities (
    entity_id          TEXT PRIMARY KEY,
    category           TEXT NOT NULL,
    code               TEXT,
    name               TEXT NOT NULL,
    title              TEXT NOT NULL DEFAULT '',
    tags               TEXT NOT NULL DEFAULT '[]',
    target_ages        TEXT NOT NULL DEFAULT '',
    pedagogy_highlight TEXT NOT NULL DEFAULT '',
    body               TEXT NOT NULL DEFAULT '',
    questions          TEXT NOT NULL DEFAULT '[]',
    trial_price_fen    INTEGER CHECK (trial_price_fen >= 0),
    original_price_fen INTEGER CHECK (original_price_fen >= 0),
    attrs              TEXT NOT NULL DEFAULT '{}',
    file_path          TEXT,
    visibility         TEXT NOT NULL DEFAULT 'public' CHECK (visibility IN ('public', 'internal')),
    is_active          INTEGER NOT NULL DEFAULT 1 CHECK (is_active IN (0, 1)),
    created_at         TEXT NOT NULL,
    updated_at         TEXT NOT NULL,
    origin             TEXT NOT NULL DEFAULT 'file' CHECK (origin IN ('file', 'admin_edited', 'admin_new')),
    file_questions     TEXT NOT NULL DEFAULT '[]',
    admin_questions    TEXT NOT NULL DEFAULT '[]'
);
CREATE INDEX IF NOT EXISTS idx_entities_category ON entities(category, is_active);

CREATE TABLE IF NOT EXISTS chunks (
    chunk_id    TEXT PRIMARY KEY,
    entity_id   TEXT NOT NULL REFERENCES entities(entity_id) ON DELETE CASCADE,
    kind        TEXT NOT NULL CHECK (kind IN ('parent', 'child')),
    parent_id   TEXT REFERENCES chunks(chunk_id) ON DELETE CASCADE,
    text        TEXT NOT NULL,
    source_file TEXT NOT NULL,
    locator     TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_chunks_entity ON chunks(entity_id, kind);

CREATE TABLE IF NOT EXISTS chat_history (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id   TEXT NOT NULL,
    role         TEXT NOT NULL CHECK (role IN ('parent', 'advisor', 'system')),
    text         TEXT NOT NULL,
    phone_masked TEXT,
    bant_score   INTEGER CHECK (bant_score BETWEEN 0 AND 100),
    created_at   TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_chat_session ON chat_history(session_id, id);

CREATE TABLE IF NOT EXISTS unanswered_queries (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    query_key  TEXT NOT NULL UNIQUE,
    query      TEXT NOT NULL,
    count      INTEGER NOT NULL DEFAULT 1,
    best_score REAL NOT NULL,
    status     TEXT NOT NULL DEFAULT 'open' CHECK (status IN ('open', 'resolved')),
    first_seen TEXT NOT NULL,
    last_seen  TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS chat_sessions (
    session_id   TEXT PRIMARY KEY,
    started_at   TEXT NOT NULL,
    last_at      TEXT NOT NULL,
    turns        INTEGER NOT NULL DEFAULT 0,
    max_score    INTEGER,
    max_grade    TEXT,
    phone_left   INTEGER NOT NULL DEFAULT 0,
    booked       INTEGER NOT NULL DEFAULT 0,
    needs_human  INTEGER NOT NULL DEFAULT 0,
    tier         TEXT NOT NULL CHECK (tier IN ('other', 'high', 'followup', 'human')),
    retain_until TEXT NOT NULL,
    purged_at    TEXT
);
CREATE INDEX IF NOT EXISTS idx_sessions_retain ON chat_sessions(purged_at, retain_until);

CREATE TABLE IF NOT EXISTS kb_uploads (
    file_id       TEXT PRIMARY KEY,
    batch_id      TEXT NOT NULL,
    original_name TEXT NOT NULL,
    kind          TEXT NOT NULL CHECK (kind IN ('pdf', 'pptx', 'image')),
    size          INTEGER NOT NULL CHECK (size > 0),
    sha256        TEXT NOT NULL UNIQUE,
    stored_path   TEXT NOT NULL,
    status        TEXT NOT NULL DEFAULT 'pending'
                  CHECK (status IN ('pending', 'parsed', 'failed', 'imported', 'discarded')),
    error         TEXT,
    created_at    TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS kb_drafts (
    draft_id   TEXT PRIMARY KEY,
    file_id    TEXT NOT NULL REFERENCES kb_uploads(file_id) ON DELETE CASCADE,
    seq        INTEGER NOT NULL,
    payload    TEXT NOT NULL,
    source     TEXT NOT NULL DEFAULT '',
    issues     TEXT NOT NULL DEFAULT '[]',
    status     TEXT NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'imported', 'discarded')),
    created_at TEXT NOT NULL,
    entity_id  TEXT
);
CREATE INDEX IF NOT EXISTS idx_drafts_file ON kb_drafts(file_id, seq);

CREATE TABLE IF NOT EXISTS demo_sync (
    source      TEXT PRIMARY KEY,
    fingerprint TEXT NOT NULL,
    synced_at   TEXT NOT NULL
);
"""


# ---------- 连接与建库 ----------
def db_path() -> Path:
    """数据库位置：环境变量 EDU_DB_PATH 优先（测试用临时库），否则为 data/edu_business.db。"""
    return Path(os.getenv("EDU_DB_PATH") or DEFAULT_DB)


@contextmanager
def connect() -> Iterator[sqlite3.Connection]:
    """一次操作一个短连接：with 块正常结束就提交，出现异常就整体回滚。"""
    conn = sqlite3.connect(db_path(), timeout=5)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    try:
        with conn:
            yield conn
    finally:
        conn.close()


def init_db() -> None:
    """建库建表、开启 WAL、升级旧版本，然后导入演示数据（已有的条目跳过）。可重复调用。"""
    path = db_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    with connect() as conn:
        conn.execute("PRAGMA journal_mode = WAL")
        conn.executescript(SCHEMA)
        _migrate(conn)
        conn.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
    seed_demo()


def _migrate(conn: sqlite3.Connection) -> None:
    """版本 1 → 2：增加 code、body、questions 字段。
    版本 → 3：演示数据统一为澄星知识库，删除 courses.json 导入的旧演示教练和课程（切片随之删除）。
    版本 → 6：增加资料来源（origin）、文件触发词、后台触发词三个字段。
    版本 → 7：新增上传文件表 kb_uploads；→ 8：新增资料草稿表 kb_drafts（都是 CREATE IF NOT EXISTS，无需迁移）。
    版本 → 9：草稿表增加 entity_id（入库后对应的资料）。
    版本 1 的库里只有这两条演示数据（当时没有其他写入入口），所以整体清空；版本 2 按业务编号删除。"""
    version = conn.execute("PRAGMA user_version").fetchone()[0]
    columns = {r[1] for r in conn.execute("PRAGMA table_info(entities)")}
    for name, ddl in (("code", "TEXT"), ("body", "TEXT NOT NULL DEFAULT ''"),
                      ("questions", "TEXT NOT NULL DEFAULT '[]'")):
        if name not in columns:
            conn.execute(f"ALTER TABLE entities ADD COLUMN {name} {ddl}")
    conn.execute("CREATE UNIQUE INDEX IF NOT EXISTS idx_entities_code ON entities(code) WHERE code IS NOT NULL")
    if version == 1:
        conn.execute("DELETE FROM entities")
    elif version == 2:
        conn.execute(f"DELETE FROM entities WHERE code IN ({', '.join('?' * len(LEGACY_DEMO_CODES))})",
                     LEGACY_DEMO_CODES)
    # → 6：资料来源标记。已有资料：来自知识库文件的记为 file（常见问法全部算文件的），其余记为后台新增
    columns = {r[1] for r in conn.execute("PRAGMA table_info(entities)")}
    if "origin" not in columns:
        conn.execute("ALTER TABLE entities ADD COLUMN origin TEXT NOT NULL DEFAULT 'file' "
                     "CHECK (origin IN ('file', 'admin_edited', 'admin_new'))")
        conn.execute("ALTER TABLE entities ADD COLUMN file_questions TEXT NOT NULL DEFAULT '[]'")
        conn.execute("ALTER TABLE entities ADD COLUMN admin_questions TEXT NOT NULL DEFAULT '[]'")
        conn.execute("UPDATE entities SET origin = 'file', file_questions = questions WHERE file_path = ?",
                     (kb_import.KB_FILE,))
        conn.execute("UPDATE entities SET origin = 'admin_new', admin_questions = questions "
                     "WHERE file_path IS NULL OR file_path != ?", (kb_import.KB_FILE,))
    # → 9：草稿入库后对应的资料
    if "entity_id" not in {r[1] for r in conn.execute("PRAGMA table_info(kb_drafts)")}:
        conn.execute("ALTER TABLE kb_drafts ADD COLUMN entity_id TEXT")


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


# ---------- 切片 ----------
def _pack(text: str, size: int) -> list[str]:
    """按句子切分后尽量装满 size 个字；单句超长时硬切。"""
    pieces: list[str] = []
    current = ""
    for sentence in (s.strip() for s in SENTENCE_END.split(text)):
        while len(sentence) > size:
            if current:
                pieces.append(current)
                current = ""
            pieces.append(sentence[:size])
            sentence = sentence[size:]
        if len(current) + len(sentence) > size:
            pieces.append(current)
            current = ""
        current += sentence
    if current:
        pieces.append(current)
    return [p for p in pieces if p]


def _insert_parent(conn: sqlite3.Connection, entity_id: str, parent_id: str, text: str,
                   source_file: str, locator: str) -> None:
    conn.execute("INSERT INTO chunks VALUES (?, ?, 'parent', NULL, ?, ?, ?)",
                 (parent_id, entity_id, text, source_file, locator))
    for i, child in enumerate(_pack(text, CHILD_SIZE)):
        conn.execute("INSERT INTO chunks VALUES (?, ?, 'child', ?, ?, ?, ?)",
                     (f"{parent_id}.c{i}", entity_id, parent_id, child, source_file, locator))


def _summary_text(row: sqlite3.Row) -> str:
    """实体基本资料 → 检索文本。只用描述字段，不含价格。"""
    head = row["name"] + (f"（{row['title']}）" if row["title"] else "")
    parts = [head + "。"]
    tags = json.loads(row["tags"])
    if tags:
        parts.append("特点：" + "、".join(tags) + "。")
    if row["target_ages"]:
        parts.append(f"适合年龄：{row['target_ages']}。")
    if row["pedagogy_highlight"]:
        parts.append(row["pedagogy_highlight"].replace("\n", "；") + "。")
    if row["body"]:
        parts.append(row["body"])
    return "".join(parts)


def _rebuild_summary(conn: sqlite3.Connection, entity_id: str) -> None:
    """重建基本资料切片：父切片 {id}#s{n}（超过 600 字时分成多段），子切片 .c{m}；
    每条常见问法单独作为子切片 {id}#s0.q{k}，命中时返回第一段基本资料。"""
    row = conn.execute("SELECT * FROM entities WHERE entity_id = ?", (entity_id,)).fetchone()
    conn.execute("DELETE FROM chunks WHERE entity_id = ? AND chunk_id LIKE ?", (entity_id, f"{entity_id}#s%"))
    source = row["file_path"] or SUMMARY_SOURCE
    locator = json.loads(row["attrs"]).get("locator") or "基本资料"
    for n, text in enumerate(_pack(_summary_text(row), PARENT_SIZE)):
        _insert_parent(conn, entity_id, f"{entity_id}#s{n}", text, source, locator)
    for k, question in enumerate(json.loads(row["questions"])):
        conn.execute("INSERT INTO chunks VALUES (?, ?, 'child', ?, ?, ?, ?)",
                     (f"{entity_id}#s0.q{k}", entity_id, f"{entity_id}#s0", question, source, locator))


def add_document(entity_id: str, source_file: str, sections: list[tuple[str, str]]) -> int:
    """给实体追加长文档（如教研 PDF 解析后的文本）。sections 为 [(页码或段落, 文本)]。返回新增的父切片数。"""
    with connect() as conn:
        if not conn.execute("SELECT 1 FROM entities WHERE entity_id = ?", (entity_id,)).fetchone():
            raise KeyError(entity_id)
        n = conn.execute("SELECT COUNT(*) FROM chunks WHERE entity_id = ? AND kind = 'parent' AND chunk_id LIKE ?",
                         (entity_id, f"{entity_id}#p%")).fetchone()[0]
        start = n
        for locator, text in sections:
            for parent_text in _pack(text, PARENT_SIZE):
                _insert_parent(conn, entity_id, f"{entity_id}#p{n}", parent_text, source_file, locator)
                n += 1
        return n - start


# ---------- 实体增删改查 ----------
def _to_entity(row: sqlite3.Row) -> Entity:
    data = dict(row)
    for key in JSON_FIELDS:
        data[key] = json.loads(data[key])
    data["is_active"] = bool(data["is_active"])
    return Entity(**data)


def _merge(*lists: list[str]) -> list[str]:
    return list(dict.fromkeys(q for lst in lists for q in lst))


def _insert_entity(conn: sqlite3.Connection, item: EntityIn, origin: str = "admin_new") -> str:
    """写入实体并生成基本资料切片（在调用方的事务内）。业务编号重复时抛出 sqlite3.IntegrityError。
    来自文件的资料，常见问法记为文件触发词；后台新增的记为后台触发词。"""
    entity_id = uuid.uuid4().hex
    now = _now()
    from_file = origin == "file"
    values = {**item.model_dump(), "entity_id": entity_id, "is_active": 1, "created_at": now, "updated_at": now,
              "origin": origin, "file_questions": item.questions if from_file else [],
              "admin_questions": [] if from_file else item.questions}
    for key in JSON_FIELDS:
        values[key] = json.dumps(values[key], ensure_ascii=False)
    conn.execute(f"INSERT INTO entities ({', '.join(COLUMNS)}) VALUES ({', '.join('?' * len(COLUMNS))})",
                 [values[c] for c in COLUMNS])
    _rebuild_summary(conn, entity_id)
    return entity_id


def create_entity(item: EntityIn, origin: str = "admin_new") -> Entity:
    with connect() as conn:
        entity_id = _insert_entity(conn, item, origin)
        return _to_entity(conn.execute("SELECT * FROM entities WHERE entity_id = ?", (entity_id,)).fetchone())


def get_entity(entity_id: str) -> Entity | None:
    with connect() as conn:
        row = conn.execute("SELECT * FROM entities WHERE entity_id = ?", (entity_id,)).fetchone()
    return _to_entity(row) if row else None


def get_entity_by_code(code: str) -> Entity | None:
    with connect() as conn:
        row = conn.execute("SELECT * FROM entities WHERE code = ?", (code,)).fetchone()
    return _to_entity(row) if row else None


def list_entities(category: str | None = None, is_active: bool | None = None,
                  limit: int = 20, offset: int = 0, origin: str | None = None,
                  keyword: str | None = None) -> tuple[list[Entity], int]:
    """按类别、状态、来源筛选，按关键词搜索（名称、编号、正文），分页。返回（当前页，总数）。"""
    where, args = [], []
    if category is not None:
        where.append("category = ?")
        args.append(category)
    if is_active is not None:
        where.append("is_active = ?")
        args.append(int(is_active))
    if origin is not None:
        where.append("origin = ?")
        args.append(origin)
    if keyword:
        where.append("(name LIKE ? OR code LIKE ? OR body LIKE ? OR title LIKE ?)")
        args.extend([f"%{keyword}%"] * 4)
    clause = f"WHERE {' AND '.join(where)}" if where else ""
    with connect() as conn:
        total = conn.execute(f"SELECT COUNT(*) FROM entities {clause}", args).fetchone()[0]
        rows = conn.execute(f"SELECT * FROM entities {clause} ORDER BY code IS NULL, code, created_at, entity_id "
                            "LIMIT ? OFFSET ?",
                            [*args, max(1, min(limit, 100)), max(0, offset)]).fetchall()
    return [_to_entity(r) for r in rows], total


def update_entity(entity_id: str, patch: EntityPatch, by_admin: bool = False) -> Entity | None:
    """只更新传入的字段；影响检索的字段有变化时，同一事务内重建基本资料切片。实体不存在返回 None。
    by_admin：后台修改了来自文件的资料内容（上下架、后台触发词不算），来源改为"后台改过"，之后文件同步不再覆盖内容。
    admin_questions：后台触发词，常见问法 = 文件触发词 + 后台触发词。"""
    changes = patch.model_dump(exclude_unset=True)
    for key, value in changes.items():
        if value is None and key not in NULLABLE:
            raise ValueError(f"{key} 不能设为空")
    with connect() as conn:
        if not _update_entity(conn, entity_id, changes, by_admin):
            return None
        return _to_entity(conn.execute("SELECT * FROM entities WHERE entity_id = ?", (entity_id,)).fetchone())


def _update_entity(conn: sqlite3.Connection, entity_id: str, changes: dict, by_admin: bool) -> bool:
    """update_entity 的实际写入（在调用方的事务内，资料导入合并时与草稿状态一起提交）。实体不存在返回 False。"""
    row = conn.execute("SELECT * FROM entities WHERE entity_id = ?", (entity_id,)).fetchone()
    if not row:
        return False
    if "admin_questions" in changes:
        changes["questions"] = _merge(json.loads(row["file_questions"]), changes["admin_questions"])
    if by_admin and row["origin"] == "file" and changes.keys() - {"is_active", "admin_questions", "questions"}:
        changes["origin"] = "admin_edited"
    if changes:
        values = {k: json.dumps(v, ensure_ascii=False) if k in JSON_FIELDS else
                  int(v) if k == "is_active" else v for k, v in changes.items()}
        values["updated_at"] = _now()
        assignments = ", ".join(f"{k} = ?" for k in values)     # 字段名来自 EntityPatch 的固定字段，不来自用户输入
        conn.execute(f"UPDATE entities SET {assignments} WHERE entity_id = ?", [*values.values(), entity_id])
        if SUMMARY_FIELDS & changes.keys():
            _rebuild_summary(conn, entity_id)
    return True


def delete_entity(entity_id: str, hard: bool = False) -> bool:
    """默认软下架（is_active = 0，检索自动排除）；hard=True 时物理删除，切片随之删除。"""
    with connect() as conn:
        if hard:
            cur = conn.execute("DELETE FROM entities WHERE entity_id = ?", (entity_id,))
        else:
            cur = conn.execute("UPDATE entities SET is_active = 0, updated_at = ? WHERE entity_id = ?",
                               (_now(), entity_id))
        return cur.rowcount > 0


# ---------- 检索与盲区 ----------
def trigger_match(query: str, audience: Audience = "parent") -> SearchHit | None:
    """家长原话基本就是某条资料的常见问法 / 触发词时（触发词完整出现、且至少占原话双字词的 TRIGGER_COVERAGE），
    不限类别返回这条资料；否则返回 None。用于按意图限定类别查不到时的补充：教务关联过的家长原话、补录的问题一定能答上
    （例：「有停车位吗」被判为校区类，只查机构、校区，查不到政策类的「停车规则」）。
    短触发词顺带出现在长句里（如"请假"出现在"老师会不会经常请假"）不算，避免跨类别答错。不记盲区。"""
    terms = _bigrams(mask_pii(query)[0])
    if not terms:
        return None
    where = "c.kind = 'child' AND c.chunk_id LIKE '%.q%' AND e.is_active = 1"
    if audience == "parent":
        where += " AND e.visibility = 'public'"
    with connect() as conn:
        rows = conn.execute(
            "SELECT c.chunk_id, c.text, c.source_file, c.locator, p.text AS context, "
            "e.entity_id, e.code, e.name, e.category FROM chunks c "
            "JOIN chunks p ON p.chunk_id = c.parent_id JOIN entities e ON e.entity_id = c.entity_id "
            f"WHERE {where}").fetchall()
    matched = []
    for row in rows:
        grams = _bigrams(row["text"])
        if grams and grams <= terms and len(grams) >= TRIGGER_COVERAGE * len(terms):
            matched.append((len(grams), row))
    if not matched:
        return None
    # 覆盖原话最多的触发词优先，再按业务编号，结果固定
    _, row = min(matched, key=lambda m: (-m[0], m[1]["code"] is None, m[1]["code"] or "", m[1]["chunk_id"]))
    return SearchHit(entity_id=row["entity_id"], code=row["code"], entity_name=row["name"], category=row["category"],
                     chunk_id=row["chunk_id"], score=1.0, matched_text=row["text"], context=row["context"],
                     citation=Citation(source_file=row["source_file"], locator=row["locator"]))


def _normalize(text: str) -> str:
    text = text.lower()
    for word, canonical in SYNONYMS:
        text = text.replace(word, canonical)
    return NOT_WORD.sub("", FILLERS.sub("", text))


def _bigrams(text: str) -> set[str]:
    s = _normalize(text)
    return {s[i:i + 2] for i in range(len(s) - 1)} or ({s} if s else set())


def _query_key(text: str) -> str:
    return NOT_WORD.sub("", text.lower())


def search(query: str, audience: Audience = "parent", k: int = 3, record_miss: bool = True,
           categories: tuple[str, ...] | list[str] | None = None) -> SearchResult:
    """检索在售实体的子切片，同一父切片只返回一次。categories 限定资料类别（见 CATEGORIES_BY_INTENT）。

    打分（0～1）：问题的双字词中，按权重计有多少出现在切片里。权重 = 逆文档频率：出现在越多条资料里的词（如"老师"）
    权重越低，少见的词（如"感统""有效"）权重越高；资料里根本没有的词权重最高，所以知识库没有的问题得分低。
    常见问法 / 触发词切片：完整出现在家长的话里（如家长说"转课到跳绳班"，包含触发词"转课"）记 1.0 分；
    只出现一部分不加分，按普通覆盖率计算。
    同分时先比问题覆盖率，再按业务编号排序，结果固定。
    最高分低于 MISS_THRESHOLD 时记入盲区表（record_miss=False 可关闭，如评测时）。
    """
    masked, _ = mask_pii(query)
    terms = _bigrams(masked)
    where = "c.kind = 'child' AND e.is_active = 1"
    if audience == "parent":
        where += " AND e.visibility = 'public'"
    with connect() as conn:
        rows = conn.execute(
            "SELECT c.chunk_id, c.text, c.source_file, c.locator, p.text AS context, "
            "e.entity_id, e.code, e.name, e.category FROM chunks c "
            "JOIN chunks p ON p.chunk_id = c.parent_id JOIN entities e ON e.entity_id = c.entity_id "
            f"WHERE {where}").fetchall()

    # 权重按当前可见的全部资料计算（不受类别限定影响），同一个词在不同类别的检索里分量一致
    grams = {row["chunk_id"]: _bigrams(row["text"]) for row in rows}
    holders: dict[str, set] = {}
    for row in rows:
        for g in grams[row["chunk_id"]]:
            holders.setdefault(g, set()).add(row["entity_id"])
    n = len({row["entity_id"] for row in rows})

    def weight(g: str) -> float:
        return math.log((n + 1) / (len(holders.get(g, ())) + 1)) + 1

    total = sum(weight(g) for g in terms)

    scored = []
    for row in rows:
        if categories and row["category"] not in categories:
            continue
        chunk_terms = grams[row["chunk_id"]]
        common = sum(weight(g) for g in terms & chunk_terms)
        coverage = common / total if total else 0.0
        score = coverage
        if ".q" in row["chunk_id"] and chunk_terms and chunk_terms <= terms:
            score = 1.0                                    # 常见问法 / 触发词完整出现在家长的话里：强匹配
        if score > 0:
            scored.append((round(score, 4), round(coverage, 4), row))
    # 同分时先比问题覆盖率，再按业务编号排序（entity_id 是随机生成的，按它排序会让结果每次建库都不同）
    scored.sort(key=lambda x: (-x[0], -x[1], x[2]["code"] is None, x[2]["code"] or "", x[2]["chunk_id"]))

    hits, seen_parents = [], set()
    for score, _, row in scored:
        parent = row["chunk_id"].rsplit(".", 1)[0]
        if parent in seen_parents:
            continue
        seen_parents.add(parent)
        hits.append(SearchHit(entity_id=row["entity_id"], code=row["code"], entity_name=row["name"],
                              category=row["category"],
                              chunk_id=row["chunk_id"], score=score, matched_text=row["text"], context=row["context"],
                              citation=Citation(source_file=row["source_file"], locator=row["locator"])))
        if len(hits) >= k:
            break

    best = hits[0].score if hits else 0.0
    missed = best < MISS_THRESHOLD
    if missed and record_miss and _query_key(masked):
        record_gap(masked, best)
    return SearchResult(query=masked, hits=hits, best_score=best, missed=missed)


ANSWER_SIZE = 160            # 长资料（老师、课程、机构）作为回答时，截取开头不超过这么多字的完整句子


def answer_text(entity_id: str) -> str | None:
    """检索命中的资料 → 给家长的回答原文（不含价格）。问答用答案；政策、校区带上名称；老师、课程、机构截取开头几句。"""
    with connect() as conn:
        row = conn.execute("SELECT * FROM entities WHERE entity_id = ?", (entity_id,)).fetchone()
    if row is None:
        return None
    if row["category"] == "faq":
        return row["body"]
    if row["category"] == "policy":
        return f"{row['name']}：{row['body']}"
    if row["category"] == "campus":
        return f"{row['name']}，{row['body']}"
    pieces = _pack(_summary_text(row), ANSWER_SIZE)
    return pieces[0] if pieces else None


def record_gap(query: str, score: float) -> None:
    """记录一次答不上的问题：同一问题（忽略标点和空白）累计次数，保留最高分。"""
    masked, _ = mask_pii(query)
    now = _now()
    with connect() as conn:
        conn.execute(
            "INSERT INTO unanswered_queries (query_key, query, count, best_score, first_seen, last_seen) "
            "VALUES (?, ?, 1, ?, ?, ?) ON CONFLICT(query_key) DO UPDATE SET "
            "count = count + 1, best_score = MAX(best_score, excluded.best_score), "
            "last_seen = excluded.last_seen, status = 'open'",
            (_query_key(masked), masked, score, now, now))


def list_gaps(status: str | None = "open", limit: int = 20) -> list[GapQuery]:
    clause, args = ("WHERE status = ?", [status]) if status else ("", [])
    with connect() as conn:
        rows = conn.execute(f"SELECT * FROM unanswered_queries {clause} ORDER BY count DESC, last_seen DESC LIMIT ?",
                            [*args, max(1, min(limit, 100))]).fetchall()
    return [GapQuery(**{k: r[k] for k in r.keys() if k != "query_key"}) for r in rows]


def resolve_gap(gap_id: int) -> bool:
    with connect() as conn:
        return conn.execute("UPDATE unanswered_queries SET status = 'resolved' WHERE id = ?", (gap_id,)).rowcount > 0


# ---------- 盲区补录（管理后台）：写答案生成问答 / 关联已有资料 / 忽略 ----------
class Conflict(Exception):
    """状态不允许这样操作（如盲区已经解决、编号重复、触发词已满），接口返回 409。
    existing：冲突的那条已有资料（entity_id、code、name……），管理页面据此引导去关联或修改。"""

    def __init__(self, message: str, existing: dict | None = None):
        super().__init__(message)
        self.existing = existing


MAX_QUESTIONS = 20           # 每条资料的常见问法 / 触发词上限（与数据模型一致）


def _gap(row: sqlite3.Row) -> GapQuery:
    return GapQuery(**{k: row[k] for k in row.keys() if k != "query_key"})


def get_gap(gap_id: int) -> GapQuery | None:
    with connect() as conn:
        row = conn.execute("SELECT * FROM unanswered_queries WHERE id = ?", (gap_id,)).fetchone()
    return _gap(row) if row else None


def list_gaps_page(status: str | None = "open", limit: int = 20, offset: int = 0) -> tuple[list[GapQuery], int]:
    """盲区分页列表：按出现次数、最近时间排序。status 为 None 时列出全部。返回（当前页，总数）。"""
    clause, args = ("WHERE status = ?", [status]) if status else ("", [])
    with connect() as conn:
        total = conn.execute(f"SELECT COUNT(*) FROM unanswered_queries {clause}", args).fetchone()[0]
        rows = conn.execute(f"SELECT * FROM unanswered_queries {clause} ORDER BY count DESC, last_seen DESC "
                            "LIMIT ? OFFSET ?", [*args, max(1, min(limit, 100)), max(0, offset)]).fetchall()
    return [_gap(r) for r in rows], total


def reopen_gap(gap_id: int) -> bool:
    with connect() as conn:
        return conn.execute("UPDATE unanswered_queries SET status = 'open' WHERE id = ?", (gap_id,)).rowcount > 0


def delete_gap(gap_id: int) -> bool:
    """忽略：无关或恶意的问题直接删除。"""
    with connect() as conn:
        return conn.execute("DELETE FROM unanswered_queries WHERE id = ?", (gap_id,)).rowcount > 0


def _open_gap(conn: sqlite3.Connection, gap_id: int) -> sqlite3.Row:
    row = conn.execute("SELECT * FROM unanswered_queries WHERE id = ?", (gap_id,)).fetchone()
    if row is None:
        raise LookupError("盲区问题不存在")
    if row["status"] != "open":
        raise Conflict("这条盲区已经解决，如需重新处理请先重新打开")
    return row


def answer_gap(gap_id: int, question: str, answer: str, label: str, extra_questions: list[str]) -> Entity:
    """写答案：生成一条后台新增的问答（编号 FA- + 问题原文生成的 6 位，同一问题每次相同），问法包括教务确认的问题、
    家长原话和补充问法；盲区标为已解决。新建与标记在同一个事务里。"""
    question, _ = mask_pii(question)
    with connect() as conn:
        gap = _open_gap(conn, gap_id)
        questions = _merge([question, gap["query"]], [mask_pii(q)[0] for q in extra_questions])
        if len(questions) > MAX_QUESTIONS:
            raise Conflict(f"问法最多 {MAX_QUESTIONS} 条")
        code = f"FA-{hashlib.sha1(question.encode('utf-8')).hexdigest()[:6].upper()}"
        old = conn.execute("SELECT * FROM entities WHERE code = ?", (code,)).fetchone()
        if old:
            raise Conflict(f"这个问题已有问答（编号 {code}），请改用「关联已有资料」，或到「资料管理」修改答案",
                           existing={"entity_id": old["entity_id"], "code": code, "name": old["name"],
                                     "category": old["category"], "public": old["visibility"] == "public",
                                     "is_active": bool(old["is_active"]), "snippet": old["body"][:60]})
        item = EntityIn(category="faq", code=code, name=question, title=label, body=answer, questions=questions,
                        attrs={"locator": f"常见问题·{label}"})
        entity_id = _insert_entity(conn, item, origin="admin_new")
        conn.execute("UPDATE unanswered_queries SET status = 'resolved' WHERE id = ?", (gap_id,))
        return _to_entity(conn.execute("SELECT * FROM entities WHERE entity_id = ?", (entity_id,)).fetchone())


def link_gap(gap_id: int, entity_id: str) -> Entity:
    """关联已有资料：知识库里有答案、只是说法没匹配上——家长原话加入这条资料的后台触发词（不算修改内容，来源不变），
    盲区标为已解决。在同一个事务里完成。"""
    with connect() as conn:
        gap = _open_gap(conn, gap_id)
        row = conn.execute("SELECT * FROM entities WHERE entity_id = ?", (entity_id,)).fetchone()
        if row is None:
            raise LookupError("资料不存在")
        if not row["is_active"]:
            raise Conflict("这条资料已下架，请先上架再关联")
        admin = _merge(json.loads(row["admin_questions"]), [gap["query"]])
        questions = _merge(json.loads(row["file_questions"]), admin)
        if len(questions) > MAX_QUESTIONS:
            raise Conflict(f"这条资料的问法已满 {MAX_QUESTIONS} 条，请先删掉一些后台触发词")
        conn.execute("UPDATE entities SET admin_questions = ?, questions = ?, updated_at = ? WHERE entity_id = ?",
                     (json.dumps(admin, ensure_ascii=False), json.dumps(questions, ensure_ascii=False), _now(),
                      entity_id))
        _rebuild_summary(conn, entity_id)
        conn.execute("UPDATE unanswered_queries SET status = 'resolved' WHERE id = ?", (gap_id,))
        return _to_entity(conn.execute("SELECT * FROM entities WHERE entity_id = ?", (entity_id,)).fetchone())


def maybe_answered(threshold: float | None = None) -> list[dict]:
    """用当前知识库把还没处理的盲区重新检索一遍，现在能答上（家长端视角、最高分达到阈值）的列出来。只提示，不改状态。"""
    threshold = MISS_THRESHOLD if threshold is None else threshold
    out = []
    for gap in list_gaps("open", limit=100):
        result = search(gap.query, "parent", 1, False)
        if result.hits and result.best_score >= threshold:
            hit = result.hits[0]
            out.append({"gap_id": gap.id, "query": gap.query, "entity_id": hit.entity_id, "code": hit.code,
                        "name": hit.entity_name,
                        "score": result.best_score})
    return out


# ---------- 会话记录（不进入检索） ----------
def record_chat(session_id: str, role: str, text: str, phone_masked: str | None = None,
                bant_score: int | None = None) -> None:
    """写入一条会话记录。文本写入前再脱敏一次；手机号只接受打码格式（如 138****0000）。"""
    if phone_masked is not None and not MASKED_PHONE.match(phone_masked):
        raise ValueError("只接受打码后的手机号")
    masked, _ = mask_pii(text)
    with connect() as conn:
        conn.execute("INSERT INTO chat_history (session_id, role, text, phone_masked, bant_score, created_at) "
                     "VALUES (?, ?, ?, ?, ?, ?)", (session_id, role, masked, phone_masked, bant_score, _now()))


def chat_of(session_id: str) -> list[dict]:
    with connect() as conn:
        rows = conn.execute("SELECT role, text, phone_masked, bant_score, created_at FROM chat_history "
                            "WHERE session_id = ? ORDER BY id", (session_id,)).fetchall()
    return [dict(r) for r in rows]


# ---------- 会话记录的保存期限：按跟进需要分档，到期只删原话、保留数字摘要 ----------
def _days(env: str, default: int) -> int:
    try:
        return max(1, int(os.getenv(env, default)))
    except ValueError:
        return default


# 档位（从低到高）→ 保存天数。会话取满足条件中最长的一档，只升不降；从最后一次对话起算
RETENTION_DAYS = {
    "other": _days("CHAT_RETENTION_OTHER_DAYS", 7),         # B、C 级，随便看看
    "high": _days("CHAT_RETENTION_HIGH_DAYS", 14),          # 等级达到过 A：顾问可能回访
    "followup": _days("CHAT_RETENTION_FOLLOWUP_DAYS", 30),  # 留了电话或预约了体验课：家长主动要求跟进
    "human": _days("CHAT_RETENTION_HUMAN_DAYS", 30),        # 投诉、医疗、要求真人、辱骂：处理纠纷、复盘服务
}
TIER_ORDER = ("other", "high", "followup", "human")
GRADE_ORDER = ("C", "B", "A")
RESOLVED_GAP_DAYS = 30       # 已解决的盲区问题，最后出现 30 天后删除


def _tier(needs_human: bool, phone_left: bool, booked: bool, grade: str | None) -> str:
    if needs_human:
        return "human"
    if phone_left or booked:
        return "followup"
    return "high" if grade == "A" else "other"


def update_session(session_id: str, *, score: int, grade: str, phone_left: bool = False, booked: bool = False,
                   needs_human: bool = False, now: datetime | None = None) -> str:
    """每轮对话后更新会话摘要和保存期限：标记只增不减（留过电话就一直算留过），最高分 / 等级取最大，
    档位只升不降，保留到期日只往后延。返回当前档位。"""
    now = now or datetime.now()
    stamp = now.isoformat(timespec="seconds")
    with connect() as conn:
        row = conn.execute("SELECT * FROM chat_sessions WHERE session_id = ?", (session_id,)).fetchone()
        if row:
            phone_left, booked = phone_left or bool(row["phone_left"]), booked or bool(row["booked"])
            needs_human = needs_human or bool(row["needs_human"])
            score = max(score, row["max_score"] or 0)
            grade = max(grade, row["max_grade"] or "C", key=GRADE_ORDER.index)
        tier = _tier(needs_human, phone_left, booked, grade)
        if row:
            tier = max(tier, row["tier"], key=TIER_ORDER.index)
        retain_until = (now + timedelta(days=RETENTION_DAYS[tier])).isoformat(timespec="seconds")
        if row:
            retain_until = max(retain_until, row["retain_until"])
            conn.execute("UPDATE chat_sessions SET last_at = ?, turns = turns + 1, max_score = ?, max_grade = ?, "
                         "phone_left = ?, booked = ?, needs_human = ?, tier = ?, retain_until = ?, purged_at = NULL "
                         "WHERE session_id = ?",
                         (stamp, score, grade, int(phone_left), int(booked), int(needs_human), tier, retain_until,
                          session_id))
        else:
            conn.execute("INSERT INTO chat_sessions (session_id, started_at, last_at, turns, max_score, max_grade, "
                         "phone_left, booked, needs_human, tier, retain_until) VALUES (?, ?, ?, 1, ?, ?, ?, ?, ?, ?, ?)",
                         (session_id, stamp, stamp, score, grade, int(phone_left), int(booked), int(needs_human),
                          tier, retain_until))
    return tier


def session_summary(session_id: str) -> dict | None:
    with connect() as conn:
        row = conn.execute("SELECT * FROM chat_sessions WHERE session_id = ?", (session_id,)).fetchone()
    return dict(row) if row else None


def purge_expired(now: datetime | None = None) -> dict:
    """删除到期会话的对话原文，只保留数字摘要（chat_sessions：时间、轮数、最高分 / 等级、是否留资 / 预约 / 需人工）；
    没有会话摘要的旧记录按最短档位（7 天）处理；已解决的盲区问题最后出现 30 天后删除。返回各项删除的数量。"""
    now = now or datetime.now()
    stamp = now.isoformat(timespec="seconds")
    orphan_before = (now - timedelta(days=RETENTION_DAYS["other"])).isoformat(timespec="seconds")
    gap_before = (now - timedelta(days=RESOLVED_GAP_DAYS)).isoformat(timespec="seconds")
    with connect() as conn:
        expired = [r[0] for r in conn.execute(
            "SELECT session_id FROM chat_sessions WHERE purged_at IS NULL AND retain_until < ?", (stamp,))]
        messages = 0
        for sid in expired:
            messages += conn.execute("DELETE FROM chat_history WHERE session_id = ?", (sid,)).rowcount
            conn.execute("UPDATE chat_sessions SET purged_at = ? WHERE session_id = ?", (stamp, sid))
        orphans = conn.execute(
            "DELETE FROM chat_history WHERE created_at < ? AND session_id NOT IN (SELECT session_id FROM chat_sessions)",
            (orphan_before,)).rowcount
        gaps = conn.execute("DELETE FROM unanswered_queries WHERE status = 'resolved' AND last_seen < ?",
                            (gap_before,)).rowcount
    return {"sessions": len(expired), "messages": messages + orphans, "resolved_gaps": gaps}


def clear_chats() -> int:
    """一键清空全部对话原文（会话摘要保留，并标记为已清除）。返回删除的消息数。"""
    stamp = _now()
    with connect() as conn:
        n = conn.execute("DELETE FROM chat_history").rowcount
        conn.execute("UPDATE chat_sessions SET purged_at = ? WHERE purged_at IS NULL", (stamp,))
    return n


# ---------- 演示数据：澄星知识库 + 触发词，按指纹同步 ----------
def demo_fingerprint() -> str:
    """演示数据文件内容的 SHA-256 指纹：任何一个文件改了一个字，指纹都会变。"""
    h = hashlib.sha256()
    for path in DEMO_FILES:
        h.update(path.read_bytes())
        h.update(b"\0")
    return h.hexdigest()


def _load_demo_files() -> tuple[dict, dict, dict]:
    kb, triggers, codes = (json.loads(path.read_text(encoding="utf-8")) for path in DEMO_FILES)
    return kb, triggers["triggers"], codes


def demo_entities() -> list[EntityIn]:
    """按当前演示数据文件生成的资料（不写库）；换版检查命令也用它预演。"""
    kb, triggers, codes = _load_demo_files()
    return kb_import.build_entities(kb, triggers, codes)


def seed_demo() -> int:
    """同步演示数据：三个演示数据文件的指纹与上次不同（或从未导入过）时，按业务编号逐条同步，内部 ID 保持不变：
    - 来自文件的资料：按文件更新全部内容；文件里删掉了就删除
    - 后台改过的资料：内容不动（以后台为准），只更新文件触发词（常见问法 = 文件触发词 + 后台触发词）；文件里删掉了也保留
    - 后台新增的资料：不动；如果文件里出现了同一个编号，跳过文件的这条并记日志
    指纹相同则什么都不做。全部在一个事务里，出错整体回滚。返回文件里的资料条数（没有变化时为 0）。"""
    fingerprint = demo_fingerprint()
    with connect() as conn:
        row = conn.execute("SELECT fingerprint FROM demo_sync WHERE source = ?", (kb_import.KB_FILE,)).fetchone()
        if row and row[0] == fingerprint:
            return 0
        items = demo_entities()
        existing = {r["code"]: r for r in conn.execute("SELECT * FROM entities WHERE code IS NOT NULL")}
        now = _now()
        for item in items:
            old = existing.get(item.code)
            if old is None:
                _insert_entity(conn, item, origin="file")
                continue
            if old["origin"] == "admin_new":
                log.warning("文件中的编号 %s 与后台新增的资料重复，跳过文件中的这条", item.code)
                continue
            values = {"file_questions": json.dumps(item.questions, ensure_ascii=False),
                      "questions": json.dumps(_merge(item.questions, json.loads(old["admin_questions"])),
                                              ensure_ascii=False), "updated_at": now}
            if old["origin"] == "file":
                dumped = item.model_dump()
                values.update({k: json.dumps(dumped[k], ensure_ascii=False) if k in JSON_FIELDS else dumped[k]
                               for k in FILE_CONTENT_FIELDS})
            assignments = ", ".join(f"{k} = ?" for k in values)
            conn.execute(f"UPDATE entities SET {assignments} WHERE entity_id = ?", [*values.values(), old["entity_id"]])
            _rebuild_summary(conn, old["entity_id"])
        codes = {item.code for item in items}
        for code, old in existing.items():
            if code not in codes and old["origin"] == "file" and old["file_path"] == kb_import.KB_FILE:
                conn.execute("DELETE FROM entities WHERE entity_id = ?", (old["entity_id"],))   # 切片随之删除
        conn.execute("INSERT INTO demo_sync (source, fingerprint, synced_at) VALUES (?, ?, ?) "
                     "ON CONFLICT(source) DO UPDATE SET fingerprint = excluded.fingerprint, synced_at = excluded.synced_at",
                     (kb_import.KB_FILE, fingerprint, now))
    return len(items)


def reset_demo(drop_admin_new: bool = False) -> dict:
    """恢复为演示数据：后台改过的资料恢复成文件版本（并清除后台触发词、重新上架）；
    drop_admin_new=True 时同时删除后台新增的资料。返回各项数量。"""
    with connect() as conn:
        restored = conn.execute("UPDATE entities SET origin = 'file', admin_questions = '[]', is_active = 1 "
                                "WHERE origin = 'admin_edited'").rowcount
        conn.execute("UPDATE entities SET admin_questions = '[]', is_active = 1 WHERE origin = 'file'")
        dropped = conn.execute("DELETE FROM entities WHERE origin = 'admin_new'").rowcount if drop_admin_new else 0
        conn.execute("DELETE FROM demo_sync")                                  # 强制下一次同步按文件重写内容
    seed_demo()
    return {"restored": restored, "dropped": dropped}
