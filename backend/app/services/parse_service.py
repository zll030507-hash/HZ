"""资料导入第二步（阶段 5）：解析上传的文件，生成资料草稿并做合规审核。草稿不进知识库，入库在阶段 6 由人工确认。
说明见 docs/admin-api.md。

流程：取出文字（PDF / PPTX 用代码读，免费；图片用视觉模型识别，收费）→ 个人信息打码 → 千问整理成资料草稿（收费）
→ 代码按规则审核（免费）→ 保存草稿，文件状态改为"已解析"；任何一步出错标"解析失败"并写明原因。

费用控制：点了才解析，先给出预计用量；与家长对话共用每日 token 上限，但至少给家长对话留 RESERVE_TOKENS；
每个文件最多 MAX_CALLS 次模型调用，超出部分不提取并在说明里写明。
"""
import asyncio
import base64
import hashlib
import json
import logging
import re
import uuid
from pathlib import Path

from pydantic import ValidationError

from .. import engine
from ..core.llm_gateway import LLMUnavailable, TaskType, gateway
from ..core.privacy import mask_pii
from ..schemas.knowledge import EntityIn
from . import kb_rules
from . import storage_service as st
from . import upload_service as up

log = logging.getLogger("parse")

RESERVE_TOKENS = 30_000           # 每日上限里至少留给家长对话的 token
MAX_CALLS = 10                    # 每个文件最多调用模型的次数（识别 + 提取）
CHUNK_CHARS = 3000                # 每次提取送给模型的最多字数
MAX_IMAGE_BYTES = 10 * 1024 * 1024
MIN_PDF_CHARS = 30                # 整份 PDF 读出的文字少于这个数，按扫描件处理
EXTRACT_PROMPT_TOKENS = 1200      # 提取提示词本身约占的 token（估算用）
OCR_TOKENS = 2500                 # 识别一张图片约用的 token（估算用，含图片和转写结果）
DUPLICATE_SCORE = 0.6             # 草稿名称在现有资料里检索达到这个分数，提示可能重复
RELATED_SCORE = 0.4               # 草稿正文在现有资料里检索达到这个分数，提示"相关资料，入库后请确认说法一致"（实测：相关的 ≥ 0.4，无关的 ≤ 0.25）
MAX_RELATED = 3

RUNNING: set[str] = set()         # 正在解析的文件（只在内存里；后端重启后需要重新点解析）
_tasks: set[asyncio.Task] = set()

CATEGORY_LABEL = {"org": "机构", "campus": "校区", "coach": "老师", "course": "课程", "policy": "政策", "faq": "问答"}
ABSOLUTE = re.compile(r"最好|最佳|最强|最专业|最权威|最优秀|第一(?![次节课阶天周个期堂])|首选|顶级|顶尖|唯一|国家级|全国领先|"
                      r"行业领先|全网|百分之百|100\s*%|绝对")
PROMISE = re.compile(r"治好|治愈|根治|包治|包过|包会|保证.{0,12}(?:改善|好转|见效|提高|提升|进步|效果)|"   # 12：实测"保证 4 周内孩子平衡力明显提高"
                     r"一定(?:能|会).{0,8}(?:改善|好转|见效|提高|提升)|无效退款|立竿见影")


class ParseError(Exception):
    """解析失败，原因直接显示给教务。"""


# ---------- 取出文字 ----------
def _pdf_segments(path: Path) -> list[tuple[str, str]]:
    from pypdf import PdfReader
    from pypdf.errors import PdfReadError
    try:
        reader = PdfReader(path)
        if reader.is_encrypted and not reader.decrypt(""):
            raise ParseError("PDF 有密码，请去掉密码后重新上传")
        segments = [(f"第{i}页", (page.extract_text() or "").strip()) for i, page in enumerate(reader.pages, 1)]
    except PdfReadError as e:
        raise ParseError(f"PDF 读取失败（{type(e).__name__}），文件可能已损坏") from None
    if sum(len(re.sub(r"\s", "", t)) for _, t in segments) < MIN_PDF_CHARS:
        raise ParseError("这份 PDF 读不出文字，可能是扫描件：暂不支持，请截图后按图片上传")
    return [(loc, t) for loc, t in segments if t]


def _shape_texts(shape) -> list[str]:
    out = []
    if shape.shape_type == 6 and hasattr(shape, "shapes"):           # 组合形状
        for s in shape.shapes:
            out += _shape_texts(s)
    if getattr(shape, "has_text_frame", False) and shape.text_frame.text.strip():
        out.append(shape.text_frame.text.strip())
    if getattr(shape, "has_table", False):
        for row in shape.table.rows:
            cells = [c.text.strip() for c in row.cells]
            if any(cells):
                out.append(" | ".join(cells))
    return out


def _pptx_segments(path: Path) -> list[tuple[str, str]]:
    from pptx import Presentation
    try:
        deck = Presentation(path)
    except Exception as e:                                          # python-pptx 对损坏文件抛的异常类型不固定
        raise ParseError(f"PPTX 读取失败（{type(e).__name__}），文件可能已损坏") from None
    segments = []
    for i, slide in enumerate(deck.slides, 1):
        texts = [t for shape in slide.shapes for t in _shape_texts(shape)]
        if slide.has_notes_slide and slide.notes_slide.notes_text_frame.text.strip():
            texts.append("备注：" + slide.notes_slide.notes_text_frame.text.strip())
        if texts:
            segments.append((f"第{i}张幻灯片", "\n".join(texts)))
    if not segments:
        raise ParseError("这份 PPTX 里没有读到文字（图片里的文字不识别），可以把幻灯片截图后按图片上传")
    return segments


def local_segments(row) -> list[tuple[str, str]] | None:
    """PDF / PPTX 在本地读出文字（免费）；图片返回 None（要用视觉模型识别）。"""
    path = up.upload_root() / row["stored_path"]
    if row["kind"] == "pdf":
        return _pdf_segments(path)
    if row["kind"] == "pptx":
        return _pptx_segments(path)
    return None


async def _ocr(row) -> list[tuple[str, str]]:
    path = up.upload_root() / row["stored_path"]
    if row["size"] > MAX_IMAGE_BYTES:
        raise ParseError(f"图片超过 {MAX_IMAGE_BYTES // 1024 // 1024} MB，请压缩后重新上传")
    mime = "image/png" if path.suffix == ".png" else "image/jpeg"
    data = base64.b64encode(await asyncio.to_thread(path.read_bytes)).decode()
    messages = [{"role": "user", "content": [
        {"type": "image_url", "image_url": {"url": f"data:{mime};base64,{data}"}},
        {"type": "text", "text": "请完整转写图片中的所有文字，保持原有顺序和分段；只输出文字本身，不要解释、不要补充。"},
    ]}]
    text = (await gateway.complete(TaskType.KB_OCR, messages)).strip()
    if not text:
        raise ParseError("图片里没有识别到文字")
    return [("图片", text)]


# ---------- 分段与估算 ----------
def _mask(segments: list[tuple[str, str]]) -> tuple[list[tuple[str, str]], bool]:
    out, found = [], False
    for loc, text in segments:
        masked, hit = mask_pii(text)
        found = found or hit
        out.append((loc, masked))
    return out, found


def chunks_of(segments: list[tuple[str, str]]) -> list[str]:
    """按页 / 幻灯片拼成每段不超过 CHUNK_CHARS 字的提取输入，每页前标出处（【第2页】），超长的页硬切。"""
    chunks, current = [], ""
    for loc, text in segments:
        for i in range(0, len(text), CHUNK_CHARS):
            piece = f"【{loc}】\n{text[i:i + CHUNK_CHARS]}\n"
            if current and len(current) + len(piece) > CHUNK_CHARS + 20:          # 20：每页出处标记的余量
                chunks.append(current)
                current = ""
            current += piece
    if current:
        chunks.append(current)
    return chunks


def _estimate_chunk(chunk: str) -> int:
    return EXTRACT_PROMPT_TOKENS + len(chunk) + min(4000, len(chunk))   # 中文约 1 字 1 token；输出按不超过输入估


def estimate(file_id: str) -> dict:
    """预计调用次数和 token（不调用模型）。PDF / PPTX 先在本地读出文字，读不出来时直接给出原因。"""
    row = _get(file_id)
    remaining = max(0, gateway.daily_budget - gateway.tokens_today() - RESERVE_TOKENS)
    try:
        segments = local_segments(row)
    except ParseError as e:
        return {"ok": False, "reason": str(e), "unreadable": True, "calls": 0, "tokens": 0, "remaining": remaining}
    if segments is None:                                    # 图片：识别 1 次 + 提取约 1 次
        calls, tokens, truncated = 2, OCR_TOKENS + EXTRACT_PROMPT_TOKENS + 3000, False
    else:
        chunks = chunks_of(_mask(segments)[0])
        truncated = len(chunks) > MAX_CALLS
        chunks = chunks[:MAX_CALLS]
        calls, tokens = len(chunks), sum(_estimate_chunk(c) for c in chunks)
    reason = blocker(tokens)
    return {"ok": reason is None, "reason": reason, "unreadable": False, "calls": calls, "tokens": tokens,
            "remaining": remaining, "truncated": truncated}


def blocker(tokens: int) -> str | None:
    """不能解析的原因：模型不可用，或今日剩余额度（扣掉留给家长对话的部分）不够。"""
    reason = gateway.status()["reason"]
    if reason:
        return f"模型暂不可用：{reason}"
    remaining = gateway.daily_budget - gateway.tokens_today() - RESERVE_TOKENS
    if tokens > remaining:
        return (f"今日剩余额度不够（预计约 {tokens:,} token，可用于解析的还剩 {max(0, remaining):,}；"
                f"每日上限里留 {RESERVE_TOKENS:,} 给家长对话）")
    return None


# ---------- 提取字段 ----------
def _extract_messages(chunk: str, filename: str) -> list[dict]:
    system = f"""你是素质教育机构的资料整理助手。下面是文件《{filename}》里的文字（【】里是页码或幻灯片编号）。
请把其中对家长有用的信息整理成一条条资料，只用原文里有的信息，不补充、不推测、不改写数字。
资料类别 category 只能是：
- faq：常见问题。name 写成家长会问的问题，body 写答案，title 写分类（基础咨询 / 试听与报名 / 上课与排课 / 教学与效果 / 价格与服务）
- course：课程。name 课程名，title 一句话目标，target_ages 适合年龄，body 班型、时长、内容等；
  价格写进 attrs.pricing：{{"unitPriceFen": 单次价（分）, "packages": [{{"sessions": 次数, "priceFen": 课包价（分）}}]}}，1 元 = 100 分
- coach：老师。name 姓名，title 职务，tags 擅长方向，target_ages 擅长年龄，pedagogy_highlight 教学风格，body 教龄、资质等
- campus：校区。name 校区名，body 地址、交通等
- policy：规章制度（请假、退费、转课等）。name 规则名，body 条款
- org：机构整体介绍（只有原文专门介绍机构时才整理）
规则：
1. 只照抄或精简原文，不概括、不推断、不润色：原文没写的字段一律留空（如没写年龄就不填 target_ages，没写职务就不填 title）。
2. 只有原文明确是课程的才归为 course；活动、通知、须知类整理成 faq 或 policy。
3. 只是顺带提到的老师、校区、机构（如"由某老师主讲""地点在某校区"），不要单独整理成一条资料。
4. 正文、名称、标签、常见问法里不要写金额，价格只放在 attrs.pricing；没有价格就不要 attrs.pricing。
5. 每条资料给 2～5 个家长可能的口语问法，放在 questions；只写这条资料能回答的问题。
6. source 写这条资料出自哪一页或哪张幻灯片，如"第2页"（不带【】）。
7. 与机构业务无关的内容（页眉页脚、版权声明、联系电话等）不要整理。
5. 只输出 JSON，不要任何解释：{{"items": [{{"category": "...", "name": "...", "title": "", "tags": [], "target_ages": "",
"pedagogy_highlight": "", "body": "...", "questions": [], "attrs": {{}}, "source": "第1页"}}]}}"""
    return [{"role": "system", "content": system}, {"role": "user", "content": chunk}]


def _parse_json(text: str) -> list[dict]:
    text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text.strip())
    data = json.loads(text)
    items = data.get("items") if isinstance(data, dict) else data
    if not isinstance(items, list):
        raise ValueError("没有 items")
    return [i for i in items if isinstance(i, dict)]


def _clip_list(value, n: int, size: int) -> list[str]:
    return [str(v).strip()[:size] for v in (value if isinstance(value, list) else []) if str(v).strip()][:n]


def normalize(item: dict, filename: str) -> tuple[EntityIn, str] | None:
    """模型输出 → 资料草稿（超长的截断，多余字段丢掉）。类别不对或没有名称的返回 None。"""
    source = str(item.get("source") or "").strip().strip("【】[]")[:30]
    attrs = item.get("attrs") if isinstance(item.get("attrs"), dict) else {}
    attrs = {**attrs, "locator": f"导入·{filename[:40]}" + (f"·{source}" if source else "")}
    try:
        entity = EntityIn(
            category=item.get("category"), name=str(item.get("name") or "").strip()[:50],
            title=str(item.get("title") or "").strip()[:100], tags=_clip_list(item.get("tags"), 10, 20),
            target_ages=str(item.get("target_ages") or "").strip()[:30],
            pedagogy_highlight=str(item.get("pedagogy_highlight") or "").strip()[:2000],
            body=str(item.get("body") or "").strip()[:4000], questions=_clip_list(item.get("questions"), 20, 50),
            attrs=attrs, visibility="public",
        )
    except ValidationError:
        return None
    return entity, source


async def _extract(chunk: str, filename: str) -> tuple[list[dict], int]:
    """提取一段；输出不是合规 JSON 时重试一次（重试也算调用次数）。返回（条目，调用次数）。"""
    last = None
    for attempt in range(2):
        text = await gateway.complete(TaskType.KB_EXTRACT, _extract_messages(chunk, filename))
        try:
            return _parse_json(text), attempt + 1
        except (ValueError, json.JSONDecodeError) as e:
            last = e
    raise ParseError(f"模型输出格式不对（{type(last).__name__}）")


# ---------- 合规审核 ----------
NUMBER = re.compile(r"\d+(?:\.\d+)?")


def _yuan(fen) -> str:
    return f"{fen / 100:g}" if isinstance(fen, int) else ""


def _unsupported_numbers(entity: EntityIn, source_text: str) -> list[str]:
    """草稿里出现、原文里却找不到的数字（含价格换算回元）。模型偶尔会自己补年龄、时长等，代码兜底查出来。"""
    known = set(NUMBER.findall(re.sub(r"(?<=\d)[,，](?=\d{3})", "", source_text)))   # 按完整数字比对（"8" 不算在 "1680" 里）
    texts = [entity.name, entity.title, entity.target_ages, entity.pedagogy_highlight, entity.body, *entity.tags]
    numbers = [n for t in texts for n in NUMBER.findall(t.replace(",", ""))]
    pricing = entity.attrs.get("pricing") or {}
    if isinstance(pricing, dict):
        numbers.append(_yuan(pricing.get("unitPriceFen")))
        for p in pricing.get("packages") or []:
            if isinstance(p, dict):
                numbers += [str(p.get("sessions", "")), _yuan(p.get("priceFen"))]
    return [n for n in dict.fromkeys(numbers) if n and n not in known]


def source_notes(text: str, pii_found: bool) -> list[str]:
    """针对整个文件的提醒（只提一次）：原文里的个人信息、绝对化 / 承诺效果 / 医疗说法（草稿里可能被模型略去，原文件仍需确认）。"""
    notes = []
    if pii_found:
        notes.append("原文件里有手机号 / 身份证号 / 邮箱，已打码后再交给模型，请确认文件是否适合使用")
    found = list(dict.fromkeys(PROMISE.findall(text) + ABSOLUTE.findall(text)
                               + [w for w in engine.SCRIPT["medicalWords"] if w in text]))
    if found:
        notes.append(f"原文里有需要注意的说法：「{'、'.join(found[:5])}」（草稿里可能没有采用，请确认原文件）")
    return notes


def audit(entity: EntityIn, source_text: str) -> list[dict]:
    """代码按规则审核一条草稿，只标问题、不改写。level：error 必须处理 / warn 提醒。"""
    issues = []
    data = entity.model_dump()
    text = " ".join([entity.name, entity.title, entity.target_ages, entity.pedagogy_highlight, entity.body,
                     *entity.tags, *entity.questions])
    for amount in dict.fromkeys(kb_rules.amounts_in_text(data)):
        issues.append({"level": "error", "rule": "amount", "message": f"文字里写了金额（{amount} 元），价格请填到价格字段"})
    problem = kb_rules.pricing_problem(entity.attrs)
    if problem:
        issues.append({"level": "error", "rule": "pricing", "message": f"价格格式不对：{problem}"})
    for m in dict.fromkeys(PROMISE.findall(text)):
        issues.append({"level": "error", "rule": "promise", "message": f"承诺效果的说法：「{m}」"})
    medical = [w for w in engine.SCRIPT["medicalWords"] if w in text]
    if medical:
        issues.append({"level": "error", "rule": "medical", "message": f"涉及医疗的说法：「{'、'.join(medical[:3])}」"})
    for m in dict.fromkeys(ABSOLUTE.findall(text)):
        issues.append({"level": "warn", "rule": "absolute", "message": f"广告法绝对化用语：「{m}」"})
    missing = _unsupported_numbers(entity, source_text)
    if missing:
        issues.append({"level": "warn", "rule": "unsupported",
                       "message": f"原文里找不到的数字：{'、'.join(missing[:5])}（可能是模型补的，请核对）"})
    if entity.category in ("faq", "policy", "campus") and not entity.body:
        issues.append({"level": "warn", "rule": "empty", "message": "正文是空的"})
    result = st.search(entity.name, "staff", 1, False)
    duplicate = None
    if result.hits and result.best_score >= DUPLICATE_SCORE:
        duplicate = result.hits[0]
        issues.append({"level": "warn", "rule": "duplicate", "code": duplicate.code, "entity_id": duplicate.entity_id,
                       "message": f"可能与现有资料重复：{duplicate.code or ''}「{duplicate.entity_name}」"})
    related = related_entities(entity, {duplicate.entity_id} if duplicate else set())
    if related:
        issues.append({"level": "warn", "rule": "related", "items": related,
                       "message": "这些资料也提到相关内容，入库后请确认说法一致："
                                  + "、".join(f"{r['code'] or ''}「{r['name']}」" for r in related)})
    return issues


def related_entities(entity: EntityIn, exclude: set[str]) -> list[dict]:
    """用草稿的名称和正文检索现有资料，得分 ≥ RELATED_SCORE 的列出来（最多 MAX_RELATED 条）。
    实测问题：请假规则合并替换为 6 小时后，问答 F12 里仍写 4 小时，知识库前后矛盾。"""
    query = f"{entity.name}。{entity.body[:200]}"
    hits = st.search(query, "staff", MAX_RELATED + len(exclude) + 1, False).hits
    return [{"entity_id": h.entity_id, "code": h.code, "name": h.entity_name, "score": round(h.score, 2)}
            for h in hits if h.score >= RELATED_SCORE and h.entity_id not in exclude][:MAX_RELATED]


# ---------- 主流程 ----------
def _get(file_id: str):
    with st.connect() as conn:
        row = conn.execute("SELECT * FROM kb_uploads WHERE file_id = ?", (file_id,)).fetchone()
    if row is None:
        raise LookupError("文件不存在")
    return row


def _set_status(file_id: str, status: str, note: str | None) -> None:
    with st.connect() as conn:
        conn.execute("UPDATE kb_uploads SET status = ?, error = ? WHERE file_id = ?", (status, note, file_id))


def text_path(row) -> Path:
    return up.upload_root() / (row["stored_path"] + ".txt")


async def parse(file_id: str) -> None:
    """解析一个文件（后台任务）。重新解析时先删掉这个文件未处理的旧草稿。"""
    row = _get(file_id)
    filename = row["original_name"]
    try:
        calls = 0
        segments = await asyncio.to_thread(local_segments, row)
        if segments is None:
            segments = await _ocr(row)
            calls += 1
        segments, pii_found = _mask(segments)
        full_text = "\n\n".join(f"【{loc}】\n{t}" for loc, t in segments)
        await asyncio.to_thread(text_path(row).write_text, full_text, "utf-8")
        chunks = chunks_of(segments)
        notes, drafts = source_notes(full_text, pii_found), []
        for i, chunk in enumerate(chunks):
            if calls >= MAX_CALLS:
                notes.append(f"文件较长，第 {i + 1}～{len(chunks)} 段（共 {len(chunks)} 段）超出每个文件 {MAX_CALLS} 次调用的上限，未提取")
                break
            stop = blocker(_estimate_chunk(chunk))                  # 每段之前重新检查：解析中途不挤占留给家长对话的额度
            if stop:
                notes.append(f"第 {i + 1}～{len(chunks)} 段未提取：{stop}")
                break
            try:
                items, used = await _extract(chunk, filename)
                calls += used
            except ParseError as e:
                calls += 2
                notes.append(f"第 {i + 1} 段：{e}")
                continue
            for item in items:
                result = normalize(item, filename)
                if result is None:
                    notes.append(f"第 {i + 1} 段有 1 条输出不完整（缺类别或名称），已跳过")
                    continue
                entity, source = result
                drafts.append((entity, source, await asyncio.to_thread(audit, entity, chunk)))
        if not drafts:
            raise ParseError("；".join(notes) or "没有整理出资料（文件里可能没有和机构业务相关的内容）")
        now = st._now()
        with st.connect() as conn:
            conn.execute("DELETE FROM kb_drafts WHERE file_id = ? AND status = 'pending'", (file_id,))
            start = conn.execute("SELECT COALESCE(MAX(seq), 0) FROM kb_drafts WHERE file_id = ?", (file_id,)).fetchone()[0]
            for n, (entity, source, issues) in enumerate(drafts, start + 1):
                conn.execute("INSERT INTO kb_drafts (draft_id, file_id, seq, payload, source, issues, status, created_at) "
                             "VALUES (?, ?, ?, ?, ?, ?, 'pending', ?)",
                             (uuid.uuid4().hex, file_id, n, json.dumps(entity.model_dump(), ensure_ascii=False), source,
                              json.dumps(issues, ensure_ascii=False), now))
        _set_status(file_id, "parsed", "；".join(notes) or None)
    except ParseError as e:
        _set_status(file_id, "failed", str(e))
    except LLMUnavailable as e:
        _set_status(file_id, "failed", f"模型暂不可用（{e}），稍后可以重新解析")
    except Exception as e:                                          # 不让后台任务静默失败
        log.exception("解析失败")
        _set_status(file_id, "failed", f"解析出错（{type(e).__name__}）")
    finally:
        RUNNING.discard(file_id)


def start(file_id: str) -> None:
    """开始后台解析。调用前由接口检查状态、预算。"""
    RUNNING.add(file_id)
    task = asyncio.create_task(parse(file_id))
    _tasks.add(task)
    task.add_done_callback(_tasks.discard)


def default_code(draft_id: str) -> str:
    """新建入库时的默认编号：IM- + 草稿编号生成的 6 位（同一条草稿每次相同）。"""
    return f"IM-{hashlib.sha1(draft_id.encode()).hexdigest()[:6].upper()}"


def draft_dict(d) -> dict:
    return {"draft_id": d["draft_id"], "file_id": d["file_id"], "seq": d["seq"], "source": d["source"],
            "status": d["status"], "entity_id": d["entity_id"], "entity": json.loads(d["payload"]),
            "issues": json.loads(d["issues"]), "default_code": default_code(d["draft_id"])}


def result(file_id: str) -> dict:
    row = _get(file_id)
    path = text_path(row)
    text = path.read_text("utf-8") if path.exists() else ""
    with st.connect() as conn:
        drafts = conn.execute("SELECT * FROM kb_drafts WHERE file_id = ? ORDER BY seq", (file_id,)).fetchall()
    return {
        "text": text[:20000], "textTruncated": len(text) > 20000,
        "drafts": [draft_dict(d) for d in drafts],
    }
