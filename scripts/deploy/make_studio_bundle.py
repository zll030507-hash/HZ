"""生成魔搭创空间（Docker 类型）部署包：build/studio/。把这个目录的内容复制到创空间仓库里推送即可（步骤见 docs/deploy-studio.md）。

部署包内容：
    Dockerfile、README.md         deploy/studio/ 下的两个文件（README 是创空间首页）
    backend/app/                  后端代码（不含测试、缓存），含打包好的前端 backend/app/static/
    backend/requirements.txt      锁定为本机测试通过的版本
    data/demo/                    演示数据（虚构）
不包含：任何密钥、.env、数据库、上传文件、训练数据、测试。

用法（在 newhackersong/ 目录下）：
    backend/.venv/Scripts/python scripts/deploy/make_studio_bundle.py            # 打包前端 + 生成部署包 + 本地试运行检查
    backend/.venv/Scripts/python scripts/deploy/make_studio_bundle.py --no-build # 跳过 npm run build（前端已是最新时）
"""
import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.request as u
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "build" / "studio"
PINNED = ("fastapi", "uvicorn", "websockets", "openai", "python-multipart", "pypdf", "python-pptx")
SECRET_NAMES = ("DASHSCOPE_API_KEY", "ADMIN_KEY", "SMALL_MODEL_KEY", "SMALL_MODEL_URL")
CHECK_PORT = 8768


def pinned_requirements() -> str:
    """requirements.txt 里的直接依赖锁定为本机虚拟环境中的版本（与测试一致）。"""
    py = ROOT / "backend/.venv/Scripts/python.exe"
    freeze = subprocess.run([str(py), "-m", "pip", "freeze"], capture_output=True, text=True, check=True).stdout
    versions = {line.split("==")[0].lower(): line.split("==")[1] for line in freeze.splitlines() if "==" in line}
    lines = ["# 由 scripts/deploy/make_studio_bundle.py 生成：直接依赖锁定为本机测试通过的版本"]
    for name in PINNED:
        extra = "[standard]" if name == "uvicorn" else ""
        lines.append(f"{name}{extra}=={versions[name]}")
    return "\n".join(lines) + "\n"


def copy_tree(src: Path, dst: Path) -> None:
    shutil.copytree(src, dst, ignore=shutil.ignore_patterns("__pycache__", "*.pyc", ".pytest_cache"))


def secret_values() -> list[str]:
    """本机的真实密钥值（环境变量或 Windows 用户环境变量），只用于检查部署包里没有它们，不打印。"""
    vals = [os.environ.get(n, "") for n in SECRET_NAMES]
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Environment") as key:
            for n in SECRET_NAMES:
                try:
                    vals.append(winreg.QueryValueEx(key, n)[0])
                except FileNotFoundError:
                    pass
    except ImportError:
        pass
    return [v for v in vals if v and len(v) >= 8]


def check_no_secrets(out: Path) -> None:
    secrets = secret_values()
    for path in out.rglob("*"):
        if path.is_file():
            data = path.read_bytes()
            for s in secrets:
                if s.encode() in data:
                    sys.exit(f"部署包里出现了本机密钥（{path.relative_to(out)}），已停止。")
    if any(out.rglob(".env*")) or any(out.rglob("*.db")):
        sys.exit("部署包里出现了 .env 或数据库文件，已停止。")


def smoke_test(out: Path) -> dict:
    """用本机 Python 在部署包里试运行后端（不设任何密钥，临时数据库），检查首页、卡片数据和管理开关。"""
    tmp = Path(tempfile.mkdtemp(prefix="studio-check-"))
    env = {k: v for k, v in os.environ.items() if k not in SECRET_NAMES}
    env.update({"EDU_DB_PATH": str(tmp / "check.db"), "KB_UPLOAD_DIR": str(tmp / "uploads"), "PYTHONIOENCODING": "utf-8"})
    proc = subprocess.Popen([str(ROOT / "backend/.venv/Scripts/python.exe"), "-m", "uvicorn", "app.main:app",
                             "--port", str(CHECK_PORT)], cwd=out / "backend", env=env,
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    base = f"http://127.0.0.1:{CHECK_PORT}"
    try:
        for _ in range(60):
            try:
                u.urlopen(base + "/api/catalog", timeout=2)
                break
            except OSError:
                time.sleep(0.5)
        index = u.urlopen(base + "/", timeout=5).read().decode("utf-8")
        catalog = json.load(u.urlopen(base + "/api/catalog", timeout=5))
        try:
            u.urlopen(base + "/api/knowledge/entities", timeout=5)
            admin = "未拦截"
        except u.HTTPError as e:
            admin = e.code
        return {"index_ok": "<div id=\"app\">" in index or "id=\"app\"" in index,
                "brand": catalog["brand"]["shortName"], "admin_without_key": admin}
    finally:
        proc.terminate()
        proc.wait(10)
        shutil.rmtree(tmp, ignore_errors=True)


def main() -> None:
    ap = argparse.ArgumentParser(description="生成魔搭创空间部署包")
    ap.add_argument("--no-build", action="store_true", help="跳过前端打包")
    args = ap.parse_args()
    if not args.no_build:
        subprocess.run("npm run build", cwd=ROOT / "frontend", shell=True, check=True, stdout=subprocess.DEVNULL)
    static = ROOT / "backend/app/static/index.html"
    if not static.exists():
        sys.exit("没有找到前端打包产物，请先在 frontend/ 运行 npm run build")

    if OUT.exists():
        shutil.rmtree(OUT)
    OUT.mkdir(parents=True)
    for name in ("Dockerfile", "README.md"):
        shutil.copy(ROOT / "deploy/studio" / name, OUT / name)
    copy_tree(ROOT / "backend/app", OUT / "backend/app")
    (OUT / "backend/requirements.txt").write_text(pinned_requirements(), encoding="utf-8")
    copy_tree(ROOT / "data/demo", OUT / "data/demo")
    shutil.copy(ROOT / "data/README.md", OUT / "data/README.md")

    check_no_secrets(OUT)
    files = [p for p in OUT.rglob("*") if p.is_file()]
    size = sum(p.stat().st_size for p in files)
    check = smoke_test(OUT)
    ok = check["index_ok"] and check["brand"] == "澄星成长" and check["admin_without_key"] == 503
    print(json.dumps({"ok": ok, "out": str(OUT.relative_to(ROOT)), "files": len(files), "size_kb": round(size / 1024),
                      "requirements": [l for l in (OUT / "backend/requirements.txt").read_text(encoding="utf-8").splitlines()
                                       if not l.startswith("#")],
                      "smoke_test": check}, ensure_ascii=False, indent=1))
    if not ok:
        sys.exit(1)


if __name__ == "__main__":
    main()
