"""换版检查：用新的知识库文件预演导入，和当前数据库比较，报告新增 / 删除 / 修改、错位风险、未登记编号、
触发词引用失效、方案卡配置缺失、剧本里的过时名称。不写数据库。有错误时退出码为 1。

用法（在项目根目录；替换知识库文件之后、重启后端之前运行）：
    backend/.venv/Scripts/python scripts/check_kb.py
    backend/.venv/Scripts/python scripts/check_kb.py --kb 新版知识库.json      # 先检查一个还没放进 data/demo 的文件
换版步骤见 docs/knowledge-db.md 第六节。
"""
import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
from app.services import kb_check  # noqa: E402


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--kb", type=Path, help="知识库文件（默认 data/demo/knowledge-base.json）")
    ap.add_argument("--triggers", type=Path, help="触发词文件（默认 data/demo/kb-triggers.json）")
    ap.add_argument("--codes", type=Path, help="编号登记表（默认 data/demo/kb-codes.json）")
    args = ap.parse_args()
    report = kb_check.check(args.kb, args.triggers, args.codes)
    print(json.dumps(report, ensure_ascii=False, indent=1))
    sys.exit(0 if report["ok"] else 1)


if __name__ == "__main__":
    main()
