"""生成家长端离线兜底用的卡片数据快照 data/demo/catalog.json（与 GET /api/catalog 相同）。

用法（在项目根目录）：backend/.venv/Scripts/python scripts/build_catalog.py
在临时空库中导入 data/demo/knowledge-base.json 后生成，不读取本机的 data/edu_business.db，结果只取决于演示数据文件。
修改知识库或 backend/app/services/catalog.py 后需要重新运行；测试 backend/tests/test_catalog.py 会检查快照是否过期。
"""
import json
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "data" / "demo" / "catalog.json"


def main() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        os.environ["EDU_DB_PATH"] = str(Path(tmp) / "catalog.db")
        sys.path.insert(0, str(ROOT / "backend"))
        from app.services import catalog, storage_service
        storage_service.init_db()
        data = catalog.build_catalog()
    OUT.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"ok": True, "output": str(OUT.relative_to(ROOT)), "course": data["course"]["name"],
                      "coach": data["coach"]["name"], "packages": len(data["pricing"]["packages"])}, ensure_ascii=False))


if __name__ == "__main__":
    main()
