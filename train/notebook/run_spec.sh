#!/usr/bin/env bash
# 推测解码对比：不开 / n-gram / suffix，依次运行（每次重新启动 vLLM，各约 4～5 分钟）
# 三者用同样的预热（验证集 50 句），保证公平；结果写到 output/results/exp04_vllm_{none,ngram,suffix}.*
# 用法（在 eduvision/ 目录下）：nohup bash train/notebook/run_spec.sh > output/run_spec.log 2>&1 &
# 查看进度：grep "=====" output/run_spec.log
set -uo pipefail
cd "$(dirname "$0")/../.."
PY=/mnt/workspace/vllm-env/bin/python
for spec in none ngram suffix; do
  echo "===== $(date '+%H:%M') 开始 $spec"
  $PY train/notebook/vllm_bench.py --model output/merged/exp04 --name "exp04_vllm_$spec" --spec "$spec" \
    > "output/bench_$spec.log" 2>&1 && echo "===== $(date '+%H:%M') $spec 完成" \
    || echo "===== 失败：$spec（详情见 output/bench_$spec.log 末尾）"
done
echo "===== 全部完成"
grep -H -A3 '"latency_single_s"' output/results/exp04_vllm_*.meta.json 2>/dev/null
