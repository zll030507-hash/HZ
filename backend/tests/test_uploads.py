"""管理后台阶段 4：批量上传。类型白名单 + 文件头核对、大小 / 数量 / 总量限制、路径安全、去重、鉴权、删除。不联网。"""
import io
import zipfile

import pytest

from app.services import storage_service as st
from app.services import upload_service as up

KEY = "test-admin-key-1234567890"
H = {"X-Admin-Key": KEY}

PDF = b"%PDF-1.4\n%demo\n1 0 obj<<>>endobj\ntrailer<<>>\n%%EOF\n"
PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 32
JPG = b"\xff\xd8\xff\xe0" + b"\x00" * 32


def pptx_bytes(with_presentation: bool = True) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("[Content_Types].xml", "<Types/>")
        if with_presentation:
            z.writestr("ppt/presentation.xml", "<p:presentation/>")
    return buf.getvalue()


@pytest.fixture(autouse=True)
def fresh(tmp_path, monkeypatch):
    monkeypatch.setenv("EDU_DB_PATH", str(tmp_path / "upload.db"))
    monkeypatch.setenv("KB_UPLOAD_DIR", str(tmp_path / "kb-uploads"))
    monkeypatch.setenv("ADMIN_KEY", KEY)
    st.init_db()


def post(client, *files):
    return client.post("/api/knowledge/uploads", headers=H, files=[("files", f) for f in files])


def stored_files() -> list:
    root = up.upload_root()
    return [p for p in root.rglob("*") if p.is_file()] if root.exists() else []


def test_four_types_accepted(client):
    r = post(client, ("课程介绍.pdf", PDF), ("宣传页.pptx", pptx_bytes()), ("海报.png", PNG), ("校区.JPEG", JPG))
    assert r.status_code == 200
    results = r.json()["results"]
    assert [x["ok"] for x in results] == [True] * 4
    assert [x["file"]["kind"] for x in results] == ["pdf", "pptx", "image", "image"]
    assert all(x["file"]["status"] == "pending" for x in results)
    files = stored_files()
    assert len(files) == 4 and {p.suffix for p in files} == {".pdf", ".pptx", ".png", ".jpg"}
    assert not any("课程介绍" in p.name for p in files)                       # 磁盘上用随机名
    assert r.json()["usage"]["used"] == sum(x["file"]["size"] for x in results)
    listed = client.get("/api/knowledge/uploads", headers=H).json()["items"]
    assert {x["original_name"] for x in listed} == {"课程介绍.pdf", "宣传页.pptx", "海报.png", "校区.JPEG"}


@pytest.mark.parametrize("name,data,reason", [
    ("工具.exe", b"MZ\x90\x00", "只支持"),
    ("改名.pdf", b"MZ\x90\x00" + b"\x00" * 20, "不符"),                     # exe 改成 .pdf
    ("假图片.png", PDF, "不符"),
    ("普通压缩包.pptx", pptx_bytes(with_presentation=False), "不符"),
    ("旧版.ppt", b"\xd0\xcf\x11\xe0", ".pptx"),
    ("空文件.pdf", b"", "空"),
])
def test_rejected_files(client, name, data, reason):
    r = post(client, (name, data), ("正常.pdf", PDF))                       # 一个不收不影响另一个
    first, second = r.json()["results"]
    assert not first["ok"] and reason in first["error"]
    assert second["ok"]
    assert len(stored_files()) == 1                                          # 不收的文件不留在磁盘上（含临时文件）


def test_file_size_limit(client, monkeypatch):
    monkeypatch.setattr(up, "MAX_FILE_BYTES", 1024)
    r = post(client, ("大文件.pdf", PDF + b"\x00" * 2000))
    assert not r.json()["results"][0]["ok"] and "超过" in r.json()["results"][0]["error"]
    assert stored_files() == []


def test_total_quota(client, monkeypatch):
    monkeypatch.setattr(up, "MAX_TOTAL_BYTES", len(PDF) + 10)
    assert post(client, ("第一个.pdf", PDF)).json()["results"][0]["ok"]
    r = post(client, ("第二个.pdf", PDF + b"x"))
    assert not r.json()["results"][0]["ok"] and "上限" in r.json()["results"][0]["error"]


def test_too_many_files(client):
    files = [(f"第{i}个.pdf", PDF + bytes([i])) for i in range(up.MAX_FILES_PER_BATCH + 1)]
    r = post(client, *files)
    assert r.status_code == 422 and "最多" in r.json()["detail"]
    assert stored_files() == []


def test_body_too_large_rejected_before_parsing(client):
    huge = str(up.MAX_FILES_PER_BATCH * up.MAX_FILE_BYTES * 2)
    r = client.post("/api/knowledge/uploads", headers={**H, "Content-Length": huge, "Content-Type": "multipart/form-data; boundary=x"},
                    content=b"--x--\r\n")
    assert r.status_code == 413


def test_path_traversal_name(client):
    r = post(client, ("../../etc/..\\逃逸.pdf", PDF))
    result = r.json()["results"][0]
    assert result["ok"] and result["file"]["original_name"] == "逃逸.pdf"
    root = up.upload_root()
    assert all(root in p.resolve().parents for p in stored_files())


def test_duplicate_detected(client):
    first = post(client, ("课程介绍.pdf", PDF)).json()["results"][0]
    again = post(client, ("另一个名字.pdf", PDF)).json()["results"][0]
    assert not again["ok"] and again["duplicate"] and again["file"]["file_id"] == first["file"]["file_id"]
    assert len(stored_files()) == 1


def test_requires_admin_key(client):
    assert client.post("/api/knowledge/uploads", files=[("files", ("a.pdf", PDF))]).status_code == 401
    assert client.get("/api/knowledge/uploads").status_code == 401


def test_no_files(client):
    r = client.post("/api/knowledge/uploads", headers=H, data={"note": "x"})
    assert r.status_code == 422


def test_delete_removes_file(client):
    file_id = post(client, ("课程介绍.pdf", PDF)).json()["results"][0]["file"]["file_id"]
    assert len(stored_files()) == 1
    assert client.delete(f"/api/knowledge/uploads/{file_id}", headers=H).status_code == 204
    assert stored_files() == [] and client.get("/api/knowledge/uploads", headers=H).json()["items"] == []
    assert client.delete(f"/api/knowledge/uploads/{file_id}", headers=H).status_code == 404
    assert post(client, ("课程介绍.pdf", PDF)).json()["results"][0]["ok"]       # 删除后可以重新上传


def test_list_filter_by_status(client):
    post(client, ("课程介绍.pdf", PDF))
    assert len(client.get("/api/knowledge/uploads", headers=H, params={"status": "pending"}).json()["items"]) == 1
    assert client.get("/api/knowledge/uploads", headers=H, params={"status": "parsed"}).json()["items"] == []
    assert client.get("/api/knowledge/uploads", headers=H, params={"status": "bad"}).status_code == 422
