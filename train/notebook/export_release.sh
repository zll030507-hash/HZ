#!/usr/bin/env bash
# 在 Notebook 上把 exp04 整理成发布包并上传到魔搭"模型"（端云协同的本地部署和比赛的模型链接都用它）。
# 用法（在 eduvision/ 目录下）：
#   bash train/notebook/export_release.sh                       # 只生成发布包 output/release/（不上传）
#   export MODELSCOPE_TOKEN=<你的魔搭访问令牌>                   # 令牌只在自己的终端里设置，不写进文件、不发给任何人
#   REPO=Harri0930/HZ-EduPulse-Understand-1.7B bash train/notebook/export_release.sh upload
# 上传前先在魔搭网页上创建同名的空模型仓库（公开）。
# 发布包：output/release/
#   合并后的完整模型（safetensors + tokenizer，约 3.4 GB）、README.md（模型说明卡）、configuration.json、
#   gguf/eduvision-understand-exp04-Q8_0.gguf（8 位量化，约 1.8 GB，本地 llama.cpp 用）、SHA256SUMS
set -euo pipefail
set +H
cd "$(dirname "$0")/../.."
MODEL=${MODEL:-output/merged/exp04}
OUT=output/release
LLAMA=${LLAMA_DIR:-/mnt/workspace/llama.cpp}
LLAMA_GIT=${LLAMA_GIT:-https://github.com/ggml-org/llama.cpp}   # 访问不了时换成可用的镜像地址
GGUF=eduvision-understand-exp04-Q8_0.gguf

[ -f "$MODEL/config.json" ] || { echo "===== 失败：没有找到 $MODEL（先运行 train/notebook/merge_lora.py）"; exit 1; }

if [ ! -f "$LLAMA/convert_hf_to_gguf.py" ]; then
  echo "下载 llama.cpp 转换脚本（只用 Python 脚本，不编译）…"
  git clone --depth 1 "$LLAMA_GIT" "$LLAMA"
fi

mkdir -p "$OUT/gguf"
if [ ! -f "$OUT/gguf/$GGUF" ]; then
  echo "转换为 GGUF（8 位量化），约 1～3 分钟…"
  PYTHONPATH="$LLAMA/gguf-py" python "$LLAMA/convert_hf_to_gguf.py" "$MODEL" --outtype q8_0 --outfile "$OUT/gguf/$GGUF"
fi

echo "整理发布包…"
cp "$MODEL"/*.safetensors "$MODEL"/*.json "$OUT"/ 2>/dev/null || true
cp "$MODEL"/*.jinja "$OUT"/ 2>/dev/null || true   # 对话模板（新版 transformers 单独存成 chat_template.jinja，漏了会导致加载后无法套用对话格式）
for f in tokenizer.json tokenizer_config.json vocab.json merges.txt generation_config.json special_tokens_map.json; do
  [ -f "$MODEL/$f" ] && cp "$MODEL/$f" "$OUT/"
done
cp train/release/README.md "$OUT/README.md"
echo '{"framework": "pytorch", "task": "text-generation"}' > "$OUT/configuration.json"
(cd "$OUT" && find . -type f ! -name SHA256SUMS -print0 | sort -z | xargs -0 sha256sum > SHA256SUMS)
du -sh "$OUT" "$OUT/gguf/$GGUF"

if [ "${1:-}" = "upload" ]; then
  : "${REPO:?请设置 REPO=<用户名>/<模型名>}"
  : "${MODELSCOPE_TOKEN:?请先 export MODELSCOPE_TOKEN=<魔搭访问令牌>}"
  modelscope login --token "$MODELSCOPE_TOKEN" > /dev/null
  echo "上传到 $REPO（约 5 GB，视网速需要几分钟到十几分钟）…"
  modelscope upload "$REPO" "$OUT" --repo-type model --commit-message "exp04 发布：合并模型 + Q8_0 GGUF + 说明卡"
  echo "完成：https://www.modelscope.cn/models/$REPO"
else
  echo "发布包已生成：$OUT（未上传；上传见脚本开头的用法）"
fi
