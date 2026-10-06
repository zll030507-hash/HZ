"""手动清理会话原文：默认只删除到期的（与后端每小时自动清理相同）；加 --all 一键清空全部对话原文。
两种方式都只删对话原文，会话的数字摘要（时间、轮数、最高等级、是否留资 / 预约 / 需人工）保留。

用法（在项目根目录）：
    backend/.venv/Scripts/python scripts/purge_chats.py            # 删除到期的
    backend/.venv/Scripts/python scripts/purge_chats.py --all      # 删除全部对话原文
操作的是 data/edu_business.db（或环境变量 EDU_DB_PATH 指定的库）。
"""
import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
from app.services import storage_service  # noqa: E402


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--all", action="store_true", help="删除全部对话原文（会话摘要保留）")
    args = ap.parse_args()
    storage_service.init_db()
    if args.all:
        result = {"messages": storage_service.clear_chats(), "mode": "all"}
    else:
        result = {**storage_service.purge_expired(), "mode": "expired",
                  "retention_days": storage_service.RETENTION_DAYS}
    print(json.dumps({"ok": True, "db": str(storage_service.db_path()), **result}, ensure_ascii=False))


if __name__ == "__main__":
    main()
