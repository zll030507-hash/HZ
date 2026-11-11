"""生成魔搭数据集发布包：build/dataset/（不提交 git）。上传到魔搭"数据集"作为比赛的数据集链接。

内容：train.jsonl、validation.jsonl（data/sft/v4，exp04 用的版本）、test.jsonl（data/eval/v1/test.jsonl，测试集 v1.1）、
retrieval_eval.jsonl（data/eval/retrieval/v1.jsonl）、knowledge_base.json（data/demo/knowledge-base.json，虚构机构）、
README.md（数据说明卡，源文件 deploy/dataset/README.md）。
每条理解数据都给出 advisor / parent / label 三列（便于在网页上直接看），训练集、验证集另保留 ms-swift 的 messages 格式。
公开前检查：不得出现不像假号码的手机号、身份证号、邮箱；不得出现本机密钥。

用法（在 newhackersong/ 目录下）：backend/.venv/Scripts/python scripts/deploy/make_dataset_bundle.py
"""
import json
import re
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from make_studio_bundle import secret_values  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "build" / "dataset"
USER = re.compile(r"顾问上一句：(.*)\n家长这一句：(.*)", re.S)
PHONE = re.compile(r"(?<!\d)1[3-9]\d[\s-]?\d{4}[\s-]?\d{4}(?!\d)")
ID_CARD = re.compile(r"(?<![0-9Xx])\d{17}[0-9Xx](?![0-9Xx])")
EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")


def read_jsonl(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def write_jsonl(path: Path, rows: list[dict]) -> None:
    path.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8")


def sft_rows(path: Path) -> list[dict]:
    out = []
    for r in read_jsonl(path):
        msgs = r["messages"]
        m = USER.match(next(x["content"] for x in msgs if x["role"] == "user"))
        if not m:
            sys.exit(f"{path.name} 里 {r.get('id')} 的格式不是'顾问上一句 / 家长这一句'")
        out.append({"id": r["id"], "advisor": m.group(1), "parent": m.group(2),
                    "label": json.loads(next(x["content"] for x in msgs if x["role"] == "assistant")), "messages": msgs})
    return out


def privacy_check(out: Path) -> dict:
    """号码必须是明显的假号码（含 4 个连续相同数字，如 0000）；不得有身份证号、邮箱、本机密钥。"""
    secrets = secret_values()
    phones = set()
    for path in out.rglob("*"):
        if not path.is_file() or path.name == "README.md":
            continue
        text = path.read_text(encoding="utf-8")
        for s in secrets:
            if s in text:
                sys.exit(f"{path.name} 里出现了本机密钥，已停止")
        if ID_CARD.search(text) or EMAIL.search(text):
            sys.exit(f"{path.name} 里出现了身份证号或邮箱样式的内容，已停止")
        phones |= {re.sub(r"\D", "", p) for p in PHONE.findall(text)}
    suspect = [p for p in phones if not re.search(r"(\d)\1{3}", p)]
    if suspect:
        sys.exit(f"有不像假号码的手机号：{suspect}，已停止")
    return {"phones": len(phones), "all_fake": True}


def main() -> None:
    if OUT.exists():
        shutil.rmtree(OUT)
    OUT.mkdir(parents=True)
    counts = {}
    for name, src in (("train", "data/sft/v4/train.jsonl"), ("validation", "data/sft/v4/val.jsonl")):
        rows = sft_rows(ROOT / src)
        write_jsonl(OUT / f"{name}.jsonl", rows)
        counts[name] = len(rows)
    test = [{k: r[k] for k in ("id", "advisor", "parent", "label", "source", "double_annotated", "notes") if k in r}
            for r in read_jsonl(ROOT / "data/eval/v1/test.jsonl")]
    write_jsonl(OUT / "test.jsonl", test)
    counts["test"] = len(test)
    retrieval = read_jsonl(ROOT / "data/eval/retrieval/v1.jsonl")
    write_jsonl(OUT / "retrieval_eval.jsonl", retrieval)
    counts["retrieval_eval"] = len(retrieval)
    shutil.copy(ROOT / "data/demo/knowledge-base.json", OUT / "knowledge_base.json")
    shutil.copy(ROOT / "deploy/dataset/README.md", OUT / "README.md")
    check = privacy_check(OUT)
    size = sum(p.stat().st_size for p in OUT.rglob("*") if p.is_file())
    print(json.dumps({"ok": True, "out": str(OUT.relative_to(ROOT)), "counts": counts, "size_kb": round(size / 1024),
                      "privacy": check}, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
