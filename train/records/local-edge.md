# 本地端云协同实测（2026-10-06）

- 机器：本机笔记本，NVIDIA RTX A1000 Laptop GPU（4 GB，驱动 595.95）、i7-12700H、32 GB 内存
- 模型：exp04 合并模型 → Notebook 上用 llama.cpp `convert_hf_to_gguf.py --outtype q8_0` 转换（Notebook 连不上 GitHub，转换脚本在本机用 `git archive` 导出后上传），随发布包上传到魔搭 `Harri0930/HZ-EduPulse-Understand-1.7B`；本机下载后 SHA256 与发布包一致
- 推理：llama.cpp b11443 Windows CUDA 13.4 版，`llama-server -ngl 99 -c 2048 -np 1 --jinja`，全部层放显卡（显存约 2.5 GB），生成约 60 token/秒
- 评测：`scripts/eval/small_live_check.py --tag exp04_local_q8 --skip-drills --skip-ws`，不设千问密钥（千问调用 0 次），超时临时放宽到 3 秒以如实记录延迟

| 部署 | 路由 | 转人工召回（漏转） | 误拒绝 | 意图 | JSON 严格 / 修复 | p50 / p90 / 最长 |
|---|---|---|---|---|---|---|
| Q8_0 显卡 | 0.857 | 0.905（6） | 0 | 0.823 | 297 / 3 | 0.79 / 0.96 / 1.37 秒 |
| Q4_K_M 显卡（由 Q8_0 再量化） | 0.793 | 0.825（11） | 0 | 0.797 | 286 / 14 | 0.71 / 0.84 / 1.23 秒 |
| Q8_0 CPU 2 线程（单句抽测 3 次） | — | — | — | — | — | 2.3～3.4 秒 |

结论：采用 Q8_0 显卡部署（与云端 bf16 准确率一致）；Q4 掉点明显不采用；CPU 太慢，创空间免费 CPU 版不跑小模型。
结果文件：`data/eval/v1/results/exp04_local_q8.*`、`exp04_local_q4.*`（不进 git）。说明见 `docs/edge-cloud.md`。
