#!/usr/bin/env bash
# 在 Notebook 上启动小模型推理服务（vLLM，OpenAI 兼容接口，suffix 推测解码），启动后自动预热。
# 用法（在 eduvision/ 目录下，先设置访问密钥）：
#   export SMALL_MODEL_KEY=<你生成的密钥>
#   bash train/notebook/serve_vllm.sh
# 服务端口 18000，只接受带密钥的请求（通过 cpolar 暴露到公网，必须设密钥）；日志 output/serve.log
# 停止服务：pkill -f "vllm serve"
set -euo pipefail
cd "$(dirname "$0")/../.."
mkdir -p output
: "${SMALL_MODEL_KEY:?请先 export SMALL_MODEL_KEY=<密钥>（服务对公网开放，必须设密钥）}"
MODEL=${MODEL:-output/merged/exp04}
PORT=${PORT:-18000}

nohup /mnt/workspace/vllm-env/bin/vllm serve "$MODEL" \
  --served-model-name eduvision-understand \
  --host 0.0.0.0 --port "$PORT" \
  --dtype bfloat16 --max-model-len 1024 --gpu-memory-utilization 0.85 \
  --api-key "$SMALL_MODEL_KEY" \
  --speculative-config '{"method": "suffix", "num_speculative_tokens": 8}' \
  > output/serve.log 2>&1 &
echo "vLLM 服务启动中（约 3～15 分钟，第一次启动会现场编译），日志：output/serve.log"

ready() {                                              # 用 Python 检查（不依赖 curl）：带密钥请求 /v1/models，返回 200 即就绪
  /mnt/workspace/vllm-env/bin/python - "$PORT" <<'PY' 2>/dev/null
import os, sys, urllib.request
req = urllib.request.Request(f"http://127.0.0.1:{sys.argv[1]}/v1/models",
                             headers={"Authorization": "Bearer " + os.environ["SMALL_MODEL_KEY"]})
sys.exit(0 if urllib.request.urlopen(req, timeout=5).status == 200 else 1)
PY
}
for i in $(seq 1 240); do                              # 最多等 20 分钟（第一次启动要现场编译 flashinfer 模块，可能超过 10 分钟）
  if ready; then
    echo "服务已就绪，开始预热"
    /mnt/workspace/vllm-env/bin/python train/notebook/warm_server.py --port "$PORT"
    exit 0
  fi
  if ! pgrep -f "vllm serve" > /dev/null; then
    echo "===== 失败：服务进程已退出，查看 output/serve.log 末尾"; tail -20 output/serve.log; exit 1
  fi
  sleep 5
done
echo "===== 失败：20 分钟内没有就绪，查看 output/serve.log 末尾（服务可能仍在后台启动，可稍后手动运行 warm_server.py）"; tail -20 output/serve.log; exit 1
