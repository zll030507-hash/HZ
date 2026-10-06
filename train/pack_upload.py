"""本地打包：把训练数据和 Notebook 用的脚本打成一个 zip，上传到魔搭 Notebook 后解压即可开始。

用法（在 newhackersong/ 目录下）：backend/.venv/Scripts/python train/pack_upload.py [--version v3]
输出：data/upload/eduvision-train-<版本>.zip（data/ 不进 git）；v2 的数据在包内 data/，其他版本在 data/<版本>/
包内结构（解压后的 eduvision/ 目录）：
    data/train.jsonl、data/val.jsonl     ms-swift messages 格式（去掉 id，避免多余字段影响加载）
    data/test_input.jsonl                测试集 300 句：id + system/user（不含答案）
    train/configs/*.sh、train/notebook/*  训练与推理脚本
全部为合成或人工编写的虚构内容，不含个人信息；号码均为明显的假号码。
"""
import argparse
import hashlib
import json
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts" / "dataset"))
from split import TRAIN_SYSTEM  # noqa: E402

TEST = ROOT / "data/eval/v1/test.jsonl"


def lines(path: Path):
    return [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines() if x.strip()]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--version", default="v2")
    version = ap.parse_args().version
    sft = ROOT / f"data/sft/{version}"
    out = ROOT / f"data/upload/eduvision-train-{version}.zip"
    sub = "data" if version == "v2" else f"data/{version}"
    out.parent.mkdir(parents=True, exist_ok=True)
    counts = {}
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for name in ("train", "val"):
            rows = [{"messages": r["messages"]} for r in lines(sft / f"{name}.jsonl")]
            z.writestr(f"eduvision/{sub}/{name}.jsonl", "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows))
            counts[name] = len(rows)
        test = [{"id": r["id"], "messages": [
            {"role": "system", "content": TRAIN_SYSTEM},
            {"role": "user", "content": f"顾问上一句：{r['advisor']}\n家长这一句：{r['parent']}"}]} for r in lines(TEST)]
        z.writestr("eduvision/data/test_input.jsonl", "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in test))
        counts["test_input"] = len(test)
        for f in sorted((ROOT / "train/configs").glob("*.sh")) + sorted(p for p in (ROOT / "train/notebook").glob("*") if p.is_file() and p.suffix in (".sh", ".py")):
            text = f.read_text(encoding="utf-8").replace("\r\n", "\n")          # Linux 上运行，统一换行符
            z.writestr(f"eduvision/{f.relative_to(ROOT).as_posix()}", text)
            counts.setdefault("scripts", []).append(f.relative_to(ROOT).as_posix())
    sha = hashlib.sha256(out.read_bytes()).hexdigest()[:16]
    print(json.dumps({"out": str(out.relative_to(ROOT)), "size_kb": out.stat().st_size // 1024, "sha256_16": sha, **counts},
                     ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
