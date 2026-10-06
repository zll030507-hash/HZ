"""管理后台阶段 5：解析与合规审核。读 PDF / PPTX、图片识别、个人信息打码后才发给模型、模型输出校验与重试、
审核规则、费用控制（预算、调用次数上限）、失败原因。全部用假模型，不联网、不产生费用。"""
import io
import json
import time

import pytest
from pptx import Presentation
from pptx.util import Inches
from pypdf import PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

from app.core.llm_gateway import LLMUnavailable, TaskType, gateway
from app.services import parse_service as ps
from app.services import storage_service as st
from app.services import upload_service as up

KEY = "test-admin-key-1234567890"
H = {"X-Admin-Key": KEY}
PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 32


def pdf_bytes(*pages: str) -> bytes:
    """生成带文字的 PDF（ASCII 文字，内置字体）；传空字符串得到没有文字的页（模拟扫描件）。"""
    w = PdfWriter()
    font = w._add_object(DictionaryObject({NameObject("/Type"): NameObject("/Font"),
                                           NameObject("/Subtype"): NameObject("/Type1"),
                                           NameObject("/BaseFont"): NameObject("/Helvetica")}))
    for text in pages:
        page = w.add_blank_page(400, 400)
        page[NameObject("/Resources")] = DictionaryObject({NameObject("/Font"): DictionaryObject({NameObject("/F1"): font})})
        stream = DecodedStreamObject()
        stream.set_data(f"BT /F1 10 Tf 10 300 Td ({text}) Tj ET".encode() if text else b"")
        page[NameObject("/Contents")] = w._add_object(stream)
    buf = io.BytesIO()
    w.write(buf)
    return buf.getvalue()


def pptx_bytes() -> bytes:
    deck = Presentation()
    slide = deck.slides.add_slide(deck.slide_layouts[5])
    slide.shapes.title.text = "暑期专注力训练营"
    table = slide.shapes.add_table(2, 2, Inches(1), Inches(2), Inches(4), Inches(1)).table
    table.cell(0, 0).text, table.cell(0, 1).text = "适合年龄", "6—10 岁"
    slide.notes_slide.notes_text_frame.text = "每期 12 次课"
    deck.slides.add_slide(deck.slide_layouts[6])                      # 空白页：没有文字，不算一段
    buf = io.BytesIO()
    deck.save(buf)
    return buf.getvalue()


ITEMS = [
    {"category": "policy", "name": "请假规则", "body": "需提前 4 小时请假。", "questions": ["怎么请假"], "source": "第1页"},
    {"category": "course", "name": "暑期专注力训练营", "title": "提升专注", "target_ages": "6—10 岁",
     "body": "12 次课，每次 60 分钟。", "attrs": {"pricing": {"unitPriceFen": 15000, "packages": [{"sessions": 12, "priceFen": 168000}]}},
     "source": "第1张幻灯片"},
    {"category": "faq", "name": "训练营多少钱？", "body": "1680 元一期，保证提高专注力，全市最好的课程。", "source": "第1页"},
    {"category": "teacher", "name": "类别不对的条目"},
]


class FakeModel:
    def __init__(self, outputs=None, error=None):
        self.calls, self.outputs, self.error = [], list(outputs or []), error

    async def __call__(self, task, messages, max_tokens=None):
        self.calls.append((task, messages))
        if self.error:
            raise self.error
        if task == TaskType.KB_OCR:
            return "澄星暑期海报\n咨询电话 13812345678"
        return self.outputs.pop(0) if self.outputs else json.dumps({"items": ITEMS}, ensure_ascii=False)


@pytest.fixture(autouse=True)
def fresh(tmp_path, monkeypatch):
    monkeypatch.setenv("EDU_DB_PATH", str(tmp_path / "parse.db"))
    monkeypatch.setenv("KB_UPLOAD_DIR", str(tmp_path / "kb-uploads"))
    monkeypatch.setenv("ADMIN_KEY", KEY)
    monkeypatch.setattr(gateway, "status", lambda: {"reason": None})   # 当作模型可用（实际调用由 FakeModel 接管）
    ps.RUNNING.clear()
    st.init_db()


@pytest.fixture
def model(monkeypatch):
    fake = FakeModel()
    monkeypatch.setattr(gateway, "complete", fake)
    return fake


def upload(client, name, data) -> str:
    r = client.post("/api/knowledge/uploads", headers=H, files=[("files", (name, data))]).json()["results"][0]
    assert r["ok"], r
    return r["file"]["file_id"]


def parse_and_wait(client, file_id) -> dict:
    r = client.post(f"/api/knowledge/uploads/{file_id}/parse", headers=H)
    assert r.status_code == 202, r.json()
    for _ in range(100):
        item = next(i for i in client.get("/api/knowledge/uploads", headers=H).json()["items"] if i["file_id"] == file_id)
        if not item["parsing"]:
            return item
        time.sleep(0.02)
    raise AssertionError("解析没有结束")


def drafts(client, file_id) -> list[dict]:
    return client.get(f"/api/knowledge/uploads/{file_id}/result", headers=H).json()["drafts"]


# ---------- 取出文字 ----------
def test_pdf_parsed_into_drafts_with_audit(client, model):
    fid = upload(client, "家长手册.pdf", pdf_bytes("Leave must be requested 4 hours ahead. Tel 13812345678", "Page two"))
    est = client.get(f"/api/knowledge/uploads/{fid}/estimate", headers=H).json()
    assert est["ok"] and est["calls"] == 1 and est["tokens"] > 0
    item = parse_and_wait(client, fid)
    assert item["status"] == "parsed" and item["drafts"] == 3
    sent = model.calls[0][1][1]["content"]
    assert "【第1页】" in sent and "【第2页】" in sent
    assert "13812345678" not in sent and "138****5678" in sent                 # 打码后才发给模型
    result = client.get(f"/api/knowledge/uploads/{fid}/result", headers=H).json()
    assert "138****5678" in result["text"] and "13812345678" not in result["text"]
    by_name = {d["entity"]["name"]: d for d in result["drafts"]}
    assert set(by_name) == {"请假规则", "暑期专注力训练营", "训练营多少钱？"}       # 类别不对的跳过
    assert by_name["请假规则"]["entity"]["attrs"]["locator"] == "导入·家长手册.pdf·第1页"
    assert by_name["暑期专注力训练营"]["entity"]["attrs"]["pricing"]["unitPriceFen"] == 15000
    rules = {i["rule"]: i["level"] for i in by_name["训练营多少钱？"]["issues"]}
    assert rules["amount"] == "error" and rules["promise"] == "error" and rules["absolute"] == "warn"
    assert rules["unsupported"] == "warn"                                     # 1680 等数字原文（假 PDF）里没有
    assert "pii" not in rules and "打码" in item["error"]                     # 个人信息只在文件层面提醒一次
    assert "跳过" in item["error"]                                              # 说明里写明跳过了 1 条


def test_pptx_text_table_and_notes(client, model):
    fid = upload(client, "训练营.pptx", pptx_bytes())
    assert parse_and_wait(client, fid)["status"] == "parsed"
    sent = model.calls[0][1][1]["content"]
    assert "【第1张幻灯片】" in sent and "暑期专注力训练营" in sent and "适合年龄 | 6—10 岁" in sent
    assert "备注：每期 12 次课" in sent and "第2张幻灯片" not in sent


def test_image_ocr_then_extract(client, model):
    fid = upload(client, "海报.png", PNG)
    assert client.get(f"/api/knowledge/uploads/{fid}/estimate", headers=H).json()["calls"] == 2
    assert parse_and_wait(client, fid)["status"] == "parsed"
    (task1, ocr), (task2, extract) = model.calls
    assert task1 == TaskType.KB_OCR and ocr[0]["content"][0]["image_url"]["url"].startswith("data:image/png;base64,")
    assert task2 == TaskType.KB_EXTRACT and "138****5678" in extract[1]["content"]


def test_scanned_pdf_fails_without_model_call(client, model):
    fid = upload(client, "扫描件.pdf", pdf_bytes("", ""))
    est = client.get(f"/api/knowledge/uploads/{fid}/estimate", headers=H).json()
    assert not est["ok"] and "扫描件" in est["reason"]
    r = client.post(f"/api/knowledge/uploads/{fid}/parse", headers=H)
    assert r.status_code == 422 and model.calls == []
    item = client.get("/api/knowledge/uploads", headers=H).json()["items"][0]
    assert item["status"] == "failed" and "扫描件" in item["error"]


# ---------- 模型输出与失败 ----------
def test_bad_json_retried_once(client, monkeypatch):
    fake = FakeModel(outputs=["不是 JSON", "```json\n" + json.dumps({"items": ITEMS[:1]}, ensure_ascii=False) + "\n```"])
    monkeypatch.setattr(gateway, "complete", fake)
    fid = upload(client, "手册.pdf", pdf_bytes("Leave must be requested 4 hours ahead."))
    assert parse_and_wait(client, fid)["status"] == "parsed" and len(fake.calls) == 2


def test_bad_json_twice_fails(client, monkeypatch):
    monkeypatch.setattr(gateway, "complete", FakeModel(outputs=["坏的", "还是坏的"]))
    fid = upload(client, "手册.pdf", pdf_bytes("Leave must be requested 4 hours ahead."))
    item = parse_and_wait(client, fid)
    assert item["status"] == "failed" and "格式不对" in item["error"]


def test_model_unavailable_marks_failed(client, monkeypatch):
    monkeypatch.setattr(gateway, "complete", FakeModel(error=LLMUnavailable("熔断中")))
    fid = upload(client, "手册.pdf", pdf_bytes("Leave must be requested 4 hours ahead."))
    item = parse_and_wait(client, fid)
    assert item["status"] == "failed" and "模型暂不可用" in item["error"]


def test_reparse_replaces_pending_drafts(client, model):
    fid = upload(client, "手册.pdf", pdf_bytes("Leave must be requested 4 hours ahead."))
    parse_and_wait(client, fid)
    parse_and_wait(client, fid)
    assert len(drafts(client, fid)) == 3


# ---------- 费用控制 ----------
def test_budget_reserve_blocks_parse(client, model, monkeypatch):
    monkeypatch.setattr(gateway, "daily_budget", ps.RESERVE_TOKENS + 100)    # 扣掉留给家长对话的部分后不够
    fid = upload(client, "手册.pdf", pdf_bytes("Leave must be requested 4 hours ahead."))
    est = client.get(f"/api/knowledge/uploads/{fid}/estimate", headers=H).json()
    assert not est["ok"] and "额度" in est["reason"]
    assert client.post(f"/api/knowledge/uploads/{fid}/parse", headers=H).status_code == 409 and model.calls == []


def test_model_disabled_blocks_parse(client, model, monkeypatch):
    monkeypatch.setattr(gateway, "status", lambda: {"reason": "未配置 API Key"})
    fid = upload(client, "手册.pdf", pdf_bytes("Leave must be requested 4 hours ahead."))
    r = client.post(f"/api/knowledge/uploads/{fid}/parse", headers=H)
    assert r.status_code == 409 and "未配置" in r.json()["detail"]


def test_max_calls_per_file(client, model, monkeypatch):
    monkeypatch.setattr(ps, "CHUNK_CHARS", 20)
    monkeypatch.setattr(ps, "MAX_CALLS", 2)
    fid = upload(client, "长文件.pdf", pdf_bytes(*[f"Page {i} has some words in it" for i in range(5)]))
    est = client.get(f"/api/knowledge/uploads/{fid}/estimate", headers=H).json()
    assert est["calls"] == 2 and est["truncated"]
    item = parse_and_wait(client, fid)
    assert len(model.calls) == 2 and "上限" in item["error"]


# ---------- 审核规则 ----------
def test_audit_rules():
    clean = ps.normalize({"category": "faq", "name": "可以停车吗？", "body": "校区门口可以停车。"}, "a.pdf")[0]
    assert ps.audit(clean, "校区门口可以停车。") == []
    bad_price = ps.normalize({"category": "course", "name": "新课", "attrs": {"pricing": {"unitPriceFen": 0}}}, "a.pdf")[0]
    assert [i["rule"] for i in ps.audit(bad_price, "新课 0 元")] == ["pricing"]
    medical = ps.normalize({"category": "faq", "name": "多动症能上吗？", "body": "可以，第一次课免费。"}, "a.pdf")[0]
    rules = [i["rule"] for i in ps.audit(medical, "")]
    assert "medical" in rules and "absolute" not in rules                 # "第一次课"不算绝对化用语
    dup = ps.normalize({"category": "policy", "name": "请假与补课规则", "body": "提前请假。"}, "a.pdf")[0]
    issue = next(i for i in ps.audit(dup, "") if i["rule"] == "duplicate")
    assert issue["code"] == "P-ATT"
    far = ps.normalize({"category": "course", "name": "平衡课", "body": "保证 4 周内孩子平衡力明显提高。"}, "a.pdf")[0]
    assert "promise" in [i["rule"] for i in ps.audit(far, "4")]          # 实测漏过：保证与提高之间隔了 10 个字
    safe = ps.normalize({"category": "policy", "name": "安全", "body": "保证上课安全，课堂全程有老师看护。"}, "a.pdf")[0]
    assert "promise" not in [i["rule"] for i in ps.audit(safe, "")]
    trial = ps.normalize({"category": "faq", "name": "体验课多少钱？", "body": "体验课 9.9 元。"}, "a.pdf")[0]
    assert "amount" not in [i["rule"] for i in ps.audit(trial, "体验课 9.9 元")]


def test_unsupported_numbers():
    """模型自己补的数字（实测：原文没写年龄，草稿写了"0-6岁"）要标出来；价格按元核对，千分位不影响。"""
    source = "暑期训练营，8—10 人小班，每次 60 分钟。单次 150 元；12 次课包 1,680 元。"
    good = ps.normalize({"category": "course", "name": "暑期训练营", "body": "8—10人小班，每次60分钟。",
                         "attrs": {"pricing": {"unitPriceFen": 15000, "packages": [{"sessions": 12, "priceFen": 168000}]}}}, "a.pdf")[0]
    assert "unsupported" not in [i["rule"] for i in ps.audit(good, source)]
    made_up = ps.normalize({"category": "course", "name": "暑期训练营", "target_ages": "0-6岁",
                            "attrs": {"pricing": {"unitPriceFen": 16000, "packages": [{"sessions": 12, "priceFen": 168000}]}}}, "a.pdf")[0]
    issue = next(i for i in ps.audit(made_up, source) if i["rule"] == "unsupported")
    assert "0" in issue["message"] and "6" in issue["message"] and "160" in issue["message"]
    part = ps.normalize({"category": "faq", "name": "x", "body": "请提前 8 小时请假。"}, "a.pdf")[0]
    assert "unsupported" in [i["rule"] for i in ps.audit(part, "课包 1680 元")]          # 8 不算在 1680 里


def test_source_notes_once_per_file():
    notes = ps.source_notes("全市最好的课程，保证提高专注力。", True)
    assert len(notes) == 2 and "打码" in notes[0] and "最好" in notes[1]
    assert ps.source_notes("普通介绍。", False) == []


def test_source_brackets_stripped():
    assert ps.normalize({"category": "faq", "name": "x", "source": "【图片】"}, "a.png")[1] == "图片"


def test_normalize_clips_and_rejects():
    long = ps.normalize({"category": "faq", "name": "问" * 80, "tags": ["a"] * 30, "questions": "不是列表"}, "a.pdf")[0]
    assert len(long.name) == 50 and len(long.tags) == 10 and long.questions == []
    assert ps.normalize({"category": "faq", "name": ""}, "a.pdf") is None
    assert ps.normalize({"category": "unknown", "name": "x"}, "a.pdf") is None


# ---------- 其他 ----------
def test_delete_removes_text_and_drafts(client, model):
    fid = upload(client, "手册.pdf", pdf_bytes("Leave must be requested 4 hours ahead."))
    parse_and_wait(client, fid)
    assert any(p.suffix == ".txt" for p in up.upload_root().rglob("*"))
    assert client.delete(f"/api/knowledge/uploads/{fid}", headers=H).status_code == 204
    assert not any(p.is_file() for p in up.upload_root().rglob("*"))
    with st.connect() as conn:
        assert conn.execute("SELECT COUNT(*) FROM kb_drafts").fetchone()[0] == 0


def test_parse_endpoints_need_key_and_existing_file(client, model):
    assert client.post("/api/knowledge/uploads/x/parse").status_code == 401
    assert client.get("/api/knowledge/uploads/nope/estimate", headers=H).status_code == 404
    assert client.post("/api/knowledge/uploads/nope/parse", headers=H).status_code == 404
    assert client.get("/api/knowledge/uploads/nope/result", headers=H).status_code == 404


def test_gateway_new_tasks_are_additive():
    from app.core.llm_gateway import Gateway
    g = Gateway()
    assert g.tasks[TaskType.KB_OCR].model == "qwen-vl-ocr" and g.tasks[TaskType.KB_EXTRACT].temperature == 0.0
    assert g.tasks[TaskType.EXTRACTION].model == "qwen-turbo" and g.tasks[TaskType.CONSULTATION].model == "qwen-plus"
