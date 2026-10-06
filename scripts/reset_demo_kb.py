"""恢复为演示数据：管理后台改过的资料恢复成知识库文件里的版本（同时清除后台触发词、重新上架）。
加 --drop-admin-new 时，同时删除后台新增的资料。会话记录、盲区问题不受影响。

用法（在项目根目录）：
    backend/.venv/Scripts/python scripts/reset_demo_kb.py
    backend/.venv/Scripts/python scripts/reset_demo_kb.py --drop-admin-new
后端正在运行时也可以执行；之后重启后端，回复模型提示词里的课程信息才会更新（家长端检索和 /api/catalog 立即生效）。
"""
import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
from app.services import storage_service  # noqa: E402


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--drop-admin-new", action="store_true", help="同时删除后台新增的资料")
    args = ap.parse_args()
    storage_service.init_db()
    result = storage_service.reset_demo(drop_admin_new=args.drop_admin_new)
    print(json.dumps({"ok": True, "db": str(storage_service.db_path()), **result}, ensure_ascii=False))


if __name__ == "__main__":
    main()
