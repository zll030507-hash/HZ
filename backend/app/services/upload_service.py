"""资料导入第一步：接收管理后台上传的文件（阶段 4，只保存，不解析、不调用模型）。说明见 docs/admin-api.md。

- 只收 PDF、PPTX、PNG、JPG/JPEG；不只看扩展名，还核对文件头（PPTX 必须是含 ppt/presentation.xml 的压缩包）
- 单个文件最多 20 MB、一次最多 10 个、上传目录总量最多 200 MB；边复制边计数，超限立即停止
- 磁盘上一律用随机文件名（data/kb-uploads/批次号/随机名.扩展名），原文件名清洗后只存进数据库用于显示
- 按内容指纹（SHA-256）去重：同一个文件再次上传时提示"已上传过"，不重复保存
"""
import hashlib
import os
import re
import shutil
import uuid
import zipfile
from pathlib import Path
from typing import BinaryIO

from . import storage_service as st

MAX_FILE_BYTES = 20 * 1024 * 1024
MAX_FILES_PER_BATCH = 10
MAX_TOTAL_BYTES = 200 * 1024 * 1024
CHUNK = 1024 * 1024
KIND_BY_EXT = {".pdf": "pdf", ".pptx": "pptx", ".png": "image", ".jpg": "image", ".jpeg": "image"}
STATUSES = ("pending", "parsed", "failed", "imported", "discarded")   # 待解析 / 已解析 / 解析失败 / 已入库 / 已放弃
UNSAFE_NAME = re.compile(r"[\x00-\x1f\x7f<>:\"|?*]")


class Rejected(Exception):
    """这个文件不收（类型、大小、总量），原因直接显示给教务。"""


def upload_root() -> Path:
    """上传目录：环境变量 KB_UPLOAD_DIR 优先（测试用临时目录），否则为 data/kb-uploads（data/ 已在 .gitignore 中排除）。"""
    return Path(os.getenv("KB_UPLOAD_DIR") or st.ROOT / "data" / "kb-uploads").resolve()


def clean_name(name: str | None) -> str:
    """原文件名只用于显示：去掉路径部分（含 ../）和控制字符，最多 100 字。"""
    base = re.split(r"[\\/]", name or "")[-1]
    base = UNSAFE_NAME.sub("", base).strip().lstrip(".") or "未命名文件"
    return base[:100]


def _kind(name: str) -> tuple[str, str]:
    ext = Path(name).suffix.lower()
    if ext == ".ppt":
        raise Rejected("不支持旧版 .ppt，请在 PowerPoint 里另存为 .pptx 后再上传")
    if ext not in KIND_BY_EXT:
        raise Rejected("只支持 PDF、PPTX、PNG、JPG 文件")
    return KIND_BY_EXT[ext], ".jpg" if ext == ".jpeg" else ext


def _content_matches(path: Path, kind: str, ext: str) -> bool:
    """核对文件头，防止把其他文件改个扩展名传上来。"""
    with path.open("rb") as f:
        head = f.read(8)
    if kind == "pdf":
        return head.startswith(b"%PDF-")
    if ext == ".png":
        return head == b"\x89PNG\r\n\x1a\n"
    if ext == ".jpg":
        return head.startswith(b"\xff\xd8\xff")
    try:                                               # pptx：只读目录，不解压内容
        with zipfile.ZipFile(path) as z:
            return "ppt/presentation.xml" in z.namelist()
    except zipfile.BadZipFile:
        return False


def _used_bytes() -> int:
    with st.connect() as conn:
        return conn.execute("SELECT COALESCE(SUM(size), 0) FROM kb_uploads").fetchone()[0]


def _row(r) -> dict:
    out = {k: r[k] for k in ("file_id", "batch_id", "original_name", "kind", "size", "status", "error", "created_at")}
    if "drafts" in r.keys():
        out["drafts"] = r["drafts"]
    return out


def save(batch_id: str, name: str | None, stream: BinaryIO) -> dict:
    """保存一个文件，返回 {name, ok, file?, duplicate?, error?}。不收的文件给出原因，不抛异常（一个失败不影响其他文件）。"""
    display = clean_name(name)
    root = upload_root()
    part = root / f".{uuid.uuid4().hex}.part"
    try:
        kind, ext = _kind(display)
        root.mkdir(parents=True, exist_ok=True)
        digest, size = hashlib.sha256(), 0
        with part.open("wb") as out:
            while chunk := stream.read(CHUNK):
                size += len(chunk)
                if size > MAX_FILE_BYTES:
                    raise Rejected(f"文件超过 {MAX_FILE_BYTES // 1024 // 1024} MB")
                digest.update(chunk)
                out.write(chunk)
        if size == 0:
            raise Rejected("文件是空的")
        if not _content_matches(part, kind, ext):
            raise Rejected("文件内容和扩展名不符（可能是改了扩展名的其他文件）")
        sha = digest.hexdigest()
        with st.connect() as conn:
            old = conn.execute("SELECT * FROM kb_uploads WHERE sha256 = ?", (sha,)).fetchone()
        if old:
            return {"name": display, "ok": False, "duplicate": True, "file": _row(old),
                    "error": f"这个文件已上传过（{old['original_name']}）"}
        if _used_bytes() + size > MAX_TOTAL_BYTES:
            raise Rejected(f"上传目录已接近 {MAX_TOTAL_BYTES // 1024 // 1024} MB 上限，请先删除不需要的文件")
        file_id = uuid.uuid4().hex
        dest = (root / batch_id / f"{file_id}{ext}").resolve()
        if root not in dest.parents:                   # 批次号由后端生成，这里再兜底一次
            raise Rejected("保存位置不合法")
        dest.parent.mkdir(exist_ok=True)
        part.replace(dest)
        with st.connect() as conn:
            conn.execute("INSERT INTO kb_uploads (file_id, batch_id, original_name, kind, size, sha256, stored_path, "
                         "status, error, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, 'pending', NULL, ?)",
                         (file_id, batch_id, display, kind, size, sha, dest.relative_to(root).as_posix(), st._now()))
            row = conn.execute("SELECT * FROM kb_uploads WHERE file_id = ?", (file_id,)).fetchone()
        return {"name": display, "ok": True, "file": _row(row)}
    except Rejected as e:
        return {"name": display, "ok": False, "error": str(e)}
    finally:
        part.unlink(missing_ok=True)


def new_batch() -> str:
    return uuid.uuid4().hex[:12]


def list_uploads(status: str | None = None) -> list[dict]:
    sql, args = ("SELECT u.*, (SELECT COUNT(*) FROM kb_drafts d WHERE d.file_id = u.file_id AND d.status = 'pending') "
                 "AS drafts FROM kb_uploads u"), ()
    if status:
        sql, args = sql + " WHERE u.status = ?", (status,)
    with st.connect() as conn:
        return [_row(r) for r in conn.execute(sql + " ORDER BY u.created_at DESC, u.rowid DESC", args)]


def usage() -> dict:
    return {"used": _used_bytes(), "limit": MAX_TOTAL_BYTES, "maxFile": MAX_FILE_BYTES, "maxFiles": MAX_FILES_PER_BATCH}


def delete(file_id: str) -> bool:
    """删除记录（草稿随之删除）和磁盘上的文件；批次目录空了一并删除。"""
    root = upload_root()
    with st.connect() as conn:
        row = conn.execute("SELECT stored_path FROM kb_uploads WHERE file_id = ?", (file_id,)).fetchone()
        if row is None:
            return False
        conn.execute("DELETE FROM kb_uploads WHERE file_id = ?", (file_id,))
    path = (root / row["stored_path"]).resolve()
    if root in path.parents:
        path.unlink(missing_ok=True)
        path.with_name(path.name + ".txt").unlink(missing_ok=True)      # 解析时保存的原文（阶段 5）
        if path.parent != root and not any(path.parent.iterdir()):
            shutil.rmtree(path.parent, ignore_errors=True)
    return True
