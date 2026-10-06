# train/

小模型训练（ms-swift + LoRA）：家长语句理解（意图路由 + 语义识别）。
输出规范见 `docs/labeling-guide.md`，整体流程见 `docs/training-plan.md`。

## 放什么
- `configs/`：每次训练的参数——基座模型、lora_rank、learning_rate、epoch、最大长度、验证集比例、ms-swift 版本、数据版本
- `records/`：每次训练的记录——目的（要验证什么）、训练损失与验证损失曲线、选用的 checkpoint、评测分数、错例分析、结论

## 不放什么
- 模型文件、checkpoint、合并后的模型：体积大，存放到魔搭**私有**模型仓库或 OSS
- 训练数据：放在 `data/`，不提交 git

## 规则
- 固定 ms-swift 版本，保证在魔搭和 PAI-DSW 上结果可以复现
- 定期保存 checkpoint 并支持断点续训；训练结果及时转存，不只放在实例里
- 每次训练只改一个主要变量，便于判断是哪个改动带来了变化

## 操作步骤（魔搭免费 Notebook，阶段 ④）
**本地准备**（Claude 完成）：`backend/.venv/Scripts/python train/pack_upload.py` → `data/upload/eduvision-train-v2.zip`

**Notebook 上（用户操作）**
1. 魔搭 → 我的 Notebook → 选 **GPU 环境**启动 → 打开 JupyterLab
2. 左侧文件栏上传 `eduvision-train-v2.zip` 到 `/mnt/workspace/`，打开 Terminal：
   ```
   cd /mnt/workspace && unzip -o eduvision-train-v2.zip && cd eduvision
   bash train/notebook/setup.sh                          # 安装 ms-swift 4.5.3，记录环境
   ```
3. **冒烟测试**（约 3～5 分钟，先确认流程通，再花正式训练的时间）：
   ```
   EXP=smoke MAX_STEPS=20 SAVE_STEPS=10 bash train/configs/exp01_qwen3-1.7b.sh
   python train/notebook/infer_test.py --adapter $(find output/smoke -type d -name "checkpoint-*" | sort -V | tail -1) --name smoke --limit 5 --show
   ```
   看 5 句输出：应当是一行 JSON（20 步还没学好，内容不对没关系，**格式**对就行）
4. **正式训练**：`bash train/configs/exp01_qwen3-1.7b.sh`（约 20～40 分钟）。结束后日志末尾找 `best_model_checkpoint`
5. **测试集推理**：
   ```
   python train/notebook/infer_test.py --adapter <best_model_checkpoint 路径> --name exp01
   ```
6. **下载回本地**（右键 → Download），放到 `newhackersong/data/eval/v1/results/`：
   - `output/results/exp01.raw.jsonl`、`output/results/exp01.meta.json`
   - `output/exp01_qwen3-1.7b.log`、`output/env.txt`
   - best checkpoint 整个目录（LoRA 权重约几十 MB）→ 放到 `newhackersong/data/models/exp01/`
7. 告诉 Claude，Claude 在本地算分：`backend/.venv/Scripts/python scripts/eval/score_model.py --raw data/eval/v1/results/exp01.raw.jsonl --meta data/eval/v1/results/exp01.meta.json --name exp01`

实验 03（数据 v3）：上传 `eduvision-train-v3.zip` 到 `/mnt/workspace/` 后 `unzip -o eduvision-train-v3.zip`（只新增 `data/v3/` 和脚本，不影响已有输出），再 `bash train/configs/exp03_qwen3-1.7b_v3.sh`。

实验 04（数据 v4）+ 实验 05（exp01 换随机种子）：上传 `eduvision-train-v4.zip` 并 `unzip -o`，然后一条命令依次训练并推理两个实验（约 40 分钟）：
`nohup bash train/notebook/run_exp04_exp05.sh > output/run_exp04_exp05.log 2>&1 &`，进度看 `tail -f output/run_exp04_exp05.log`。

实验 02（Qwen3-0.6B 对照）步骤相同：`bash train/configs/exp02_qwen3-0.6b.sh`，推理时加 `--base Qwen/Qwen3-0.6B --name exp02`。

**注意**：免费实例可能被回收、`/mnt/workspace` 以外的文件会丢失；训练结果及时下载。Notebook 上只有虚构的合成数据，没有个人信息和密钥。

## vLLM 延迟测试（部署前，只在 Notebook 上测，不接入线上）
上传 `data/upload/eduvision-vllm-scripts.zip`（只含 3 个脚本）到 `/mnt/workspace/`，`unzip -o` 后在 `eduvision/` 下：
1. 合并 LoRA（训练环境）：`python train/notebook/merge_lora.py --adapter output/exp04_qwen3-1.7b_v4/v0-20261006-084236/checkpoint-630 --out output/merged/exp04`
2. 安装 vLLM（单独的虚拟环境 `/mnt/workspace/vllm-env`，不影响 ms-swift）：`bash train/notebook/setup_vllm.sh`
3. 测速 + 测试集推理：`/mnt/workspace/vllm-env/bin/python train/notebook/vllm_bench.py --model output/merged/exp04 --name exp04_vllm`
4. 下载 `output/results/exp04_vllm.raw.jsonl`、`exp04_vllm.meta.json`、`output/env_vllm.txt`，本地用 `score_model.py` 算分，确认换推理引擎后准确率不变

## 小模型接入实测（Notebook 上的 vLLM 服务 → cpolar → 本机后端）
本机后端的降级顺序：小模型 → 千问 API → 关键词规则（`backend/app/understanding.py`、`llm_gateway.py` 的小模型通道）。
上传 `data/upload/eduvision-serve-scripts.zip` 并 `unzip -o`，在 `eduvision/` 下：
1. 生成访问密钥（只在自己的终端里看，不发给任何人）：`python -c "import secrets;print(secrets.token_urlsafe(24))"`，然后 `export SMALL_MODEL_KEY=<密钥>`
2. 启动服务并预热（约 4～5 分钟）：`bash train/notebook/serve_vllm.sh`
3. 安装 cpolar：`bash train/notebook/setup_cpolar.sh`；登录：`/mnt/workspace/cpolar/cpolar authtoken <你的 authtoken>`；开隧道：`nohup /mnt/workspace/cpolar/cpolar http 18000 > output/cpolar.log 2>&1 &`；公网地址在 cpolar 网站"在线隧道列表"查看
4. 本机设置 Windows 用户环境变量 `SMALL_MODEL_URL`（公网地址 + `/v1`）和 `SMALL_MODEL_KEY`，然后由 Claude 运行 `scripts/eval/small_live_check.py`
停止：`pkill -f "vllm serve"`、`pkill -f cpolar`。不设置 `SMALL_MODEL_URL` 时后端和以前完全一样（只用千问 API）。
