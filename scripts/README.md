# scripts/

辅助脚本。

## 放什么
- 构建脚本：打包前端并输出到 `backend/app/static/`
- 启动脚本：本机启动后端
- 演示数据生成脚本：生成 `data/demo/` 中的虚构数据
- 连通性测试脚本：验证 WebSocket 在本机和公网链接下是否正常

## 规则
- 一个脚本只做一件事
- 输出结构化结果（如 JSON），出错时给出原因和处理建议
- 密钥从环境变量读取

## 演示数据脚本
| 脚本 | 作用 |
|---|---|
| `check_kb.py` | 换版检查：用新的知识库文件预演导入，报告新增 / 删除 / 修改、错位风险、未登记编号、触发词引用失效、方案卡配置缺失、剧本里的过时名称；不改数据库，有错误时退出码为 1 |
| `reset_demo_kb.py` | 恢复为演示数据：后台改过的资料恢复成文件版本；`--drop-admin-new` 同时删除后台新增的资料 |
| `purge_chats.py` | 手动清理会话原文：默认删除到期的（与后端每小时自动清理相同），`--all` 一键清空全部原文；会话的数字摘要保留 |
| `build_catalog.py` | 生成家长端离线兜底快照 `data/demo/catalog.json`（与 `GET /api/catalog` 相同）。在临时空库中导入知识库后生成，不读本机数据库。改了知识库或 `backend/app/services/catalog.py` 后运行：`backend/.venv/Scripts/python scripts/build_catalog.py` |

## 本地端云协同（`local/`）
| 脚本 | 作用 |
|---|---|
| `start_edge.ps1` | 本机显卡启动自训练理解小模型（llama.cpp）并启动接好它的后端；`-ModelOnly` 只检查模型能否启动。说明见 `docs/edge-cloud.md` |

## 部署脚本（`deploy/`）
| 脚本 | 作用 |
|---|---|
| `make_studio_bundle.py` | 生成魔搭创空间（Docker）部署包 `build/studio/`：打包前端、复制后端和演示数据、锁定依赖版本，检查没有密钥 / 数据库，并在本机试运行。步骤见 `docs/deploy-studio.md` |
| `make_dataset_bundle.py` | 生成魔搭数据集发布包 `build/dataset/`（训练 / 验证 / 测试集、检索评测集、虚构知识库、说明卡 `deploy/dataset/README.md`），公开前检查号码都是假号码、没有身份证号 / 邮箱 / 密钥 |
| `make_notebook.py` | 生成比赛用 Notebook `deploy/notebook/HZ-EduPulse-understand-demo.ipynb`：从魔搭下载模型 → 理解示例 → 抽样评测，不需要密钥 |

## 验收脚本（`acceptance/`）
| 脚本 | 作用 |
|---|---|
| `full_flow.py` | 全流程验收：在临时数据库里启动真实后端，模拟家长端和驾驶舱，走完"知识问答 → 记盲区 → 上传测试 PDF → 解析 → 审核入库 / 合并 → 关联盲区 → 入库后再问 → 医疗、转人工 → 留资预约"，逐项判定通过与否，记录写到 `data/eval/acceptance/`，有不通过时退出码为 1。默认不调用模型（免费）；`--live` 调用真实小模型和千问（约 3,000～5,000 token，先征得用户同意） |

## 训练数据脚本（`dataset/`，阶段 ②）
用后端的虚拟环境运行：`backend/.venv/Scripts/python scripts/dataset/<脚本>.py`，各脚本开头有详细用法。

| 脚本 | 作用 |
|---|---|
| `plan.py` | 生成造句计划：意图配额、顾问上一句、说话风格、难例 |
| `generate.py` | 第 1 步造句（老师模型 qwen-plus），支持断点续跑；`--variant test` 用于测试集 |
| `label.py` | 第 2 步标注（老师模型 qwen-max），与目标规格对比：一致 / 冲突 / 不合规 |
| `validate.py` | 质量过滤（格式、去重、隐私、长度）与覆盖统计 |
| `split.py` | 切分训练 / 验证集，转成 ms-swift 格式，排除与测试集近似重复的句子 |
| `review.py` | 人工审核：导出 / 导入 Excel、两人一致性 κ、分歧清单、手写测试句模板 |
| `common.py` | 公共部分；数据脚本的累计 token 上限由环境变量 `DATA_TOKEN_CAP` 控制（默认 5,100,000），用量记在 `data/usage-ledger.json` |

测试（假老师模型，不联网）：`backend/.venv/Scripts/python -m pytest scripts/dataset/tests -q`

## 评测脚本（`eval/`，阶段 ③）
| 脚本 | 作用 |
|---|---|
| `baseline.py` | 在测试集上评测关键词规则 / qwen-turbo / qwen-plus，结果写到 `data/eval/v1/results/`；用量单独记在 `data/eval-ledger.json`，上限由 `EVAL_TOKEN_CAP` 控制（默认 1,500,000） |
| `metrics.py` | 指标：逐字段对比、风险识别、路由准确率、漏转人工 |
| `small_live_check.py` | 小模型接入实测：测试集准确率、端到端延迟、降级演练、真实后端对话（`--skip-ws` 跳过对话，`--skip-drills` 跳过降级演练，`--tag` 另存结果，如本地部署 `exp04_local_q8`）。需要 `SMALL_MODEL_URL` / `SMALL_MODEL_KEY` / `DASHSCOPE_API_KEY` |
| `retrieval.py` | 知识库检索评测：审核表导出 / 导回（`export` / `import`；审核表只显示中文资料名称和原文，下拉选择判断，编号列隐藏），在 `data/eval/retrieval/v1.jsonl` 上评测检索并扫描盲区阈值（`run`）。不联网、不花钱，在临时空库中导入知识库，结果写到 `data/eval/retrieval/results/`；`model-input` 生成小模型推理输入，`run --pred` 增加小模型意图模式；`intent+trigger`、`model_i2+trigger` 模式与线上规则一致（限定类别查不到时整句命中触发词）。报告见 `docs/eval-retrieval.md` |

测试（不联网）：`backend/.venv/Scripts/python -m pytest scripts/eval/tests -q`

