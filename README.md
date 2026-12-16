# HZ EduPulse（EduVision）

面向少儿素质教育机构的 **AI 双端协同招生转化系统**：家长端由 AI 顾问接待咨询，机构端驾驶舱实时同步线索、孩子画像与跟进建议，帮助课程顾问把咨询对话转化为留资与体验课预约。

![HZ EduPulse 双端演示：家长端 AI 顾问 + 机构端实时驾驶舱](docs/assets/edupulse-dashboard.jpg)

> 上图为演示沙盒界面，图中机构、学员与经营数据均为虚构演示数据。

## 它解决什么问题

素质教育机构的招生咨询高度依赖人工：家长的问题重复（价格、校区、师资、退费规则），顾问回复慢、口径不一致；同时，家长在对话中透露的孩子情况、意向强弱、核心顾虑，往往没有被结构化记录，顾问跟进全靠经验。

HZ EduPulse 把这条链路做成双端协同：

- **家长端（Kiosk）**：家长与 AI 顾问对话，AI 基于机构知识库回答问题并标注出处，在对话中生成课程方案卡，引导留资与预约体验课。
- **机构端（Cockpit）**：顾问实时看到线索队列、意向评分、家长关注点分布、转化漏斗，以及 AI 答不上来的「知识库未命中预警」，可以当场补录资料、闭环跟进。

## 核心功能

- **双端实时联动**：家长端对话经 WebSocket 实时推送到机构端，回复与分析分路广播、互不阻塞；断线自动重连，后端不可用时家长端可退回本地剧本继续演示。
- **知识库问答（带出处）**：课程、价格、校区、政策等资料进入 SQLite 知识库；回答先检索命中资料，回复模型只润色语气，数字与名称不许改动，气泡下方显示出处，杜绝报价幻觉。
- **意向评分由代码计算**：BANT 四项评分与价格计算全部由规则代码完成，不交给大模型，保证结果确定、可解释。
- **知识盲区闭环**：AI 答不上来的问题自动记入盲区并在驾驶舱预警；教务可在管理后台写答案、关联已有资料或忽略，补录后立即生效。
- **资料导入与合规审核**：支持 PDF / PPTX / 图片上传解析，模型整理成资料草稿后经代码合规审核（价格格式、原文数字核对等），人工逐条确认后才入库，不做一键入库。
- **自训练理解小模型**：基于 Qwen3-1.7B + LoRA 微调的家长语句理解模型（意图路由 + 语义识别），可通过 vLLM / llama.cpp 部署，超时或不可用时自动退回千问 API，形成三级降级。
- **隐私与成本控制**：后端只接收打码后的手机号；会话原文按跟进需要分档保存、到期删除；模型调用有频率限制、熔断与每日 token 上限。

## 系统架构

```text
家长端输入（快捷气泡 / 自由输入）
  → WebSocket → FastAPI
  → 输入安全审查 + 调用频率限制
  → 理解层：自训练小模型 / 千问 API（Pydantic 校验结构化输出）
  → 路由层（代码决策）：知识库检索 / 规则模板 / 剧本兜底 / 模型回复
  → BANT 评分与价格计算（代码规则）
  → 输出安全审查
  → WebSocket 推送 → 家长端（回复 / 方案卡）+ 机构端（画像 / 线索 / 预警）
```

设计原则：**模型只负责理解和生成，分数、价格等确定性结果一律由代码计算；所有模型调用统一经过网关**（超时、熔断、预算、用量统计在一处收口）。

## 技术栈

| 层 | 技术 |
|---|---|
| 前端 | Vue 3 + Vite + Tailwind CSS + Pinia + ECharts，原生 WebSocket |
| 后端 | Python 3.10+、FastAPI、Pydantic、SQLite（WAL） |
| 大模型 | 阿里云百炼千问 API（OpenAI 兼容接口），统一模型网关 |
| 小模型 | Qwen3-1.7B + ms-swift LoRA 微调，vLLM / llama.cpp（GGUF）推理 |
| 测试 | pytest 自动化测试 + 全流程验收脚本（模拟家长端与驾驶舱） |

## 评测记录（可复现）

项目内的关键结论都有评测集和记录支撑，详见 `docs/` 与 `train/records/`：

- 知识库检索评测集 v1（129 题，调参 / 测试各半）：测试集回答准确率 1.00、覆盖率由 0.04 提升至 0.50、盲区识别 1.00，见 [`docs/eval-retrieval.md`](docs/eval-retrieval.md)。
- 理解小模型（exp04，Qwen3-1.7B + LoRA）：300 句测试集路由准确率 0.85、转人工召回 0.90、误拒绝 0，与千问 plus 相当；vLLM + suffix 推测解码单句延迟 p50 0.107 秒，见 `train/records/`。
- 全流程验收：免费模式 31/31、真实模型模式 29/29 通过，见 [`docs/admin-acceptance.md`](docs/admin-acceptance.md)。

## 快速开始

后端（在 `backend/` 目录下）：

```bash
python -m venv .venv
.venv/Scripts/python -m pip install -r requirements-dev.txt
.venv/Scripts/python -m pytest -q
.venv/Scripts/python -m uvicorn app.main:app --port 8000
```

前端在 `frontend/` 目录下用 Vite 开发或打包，打包产物输出到 `backend/app/static/` 由 FastAPI 托管。环境变量说明见 [`backend/README.md`](backend/README.md)；不设置 `DASHSCOPE_API_KEY` 时模型不可用，系统自动走剧本兜底，仍可完整演示。

## 目录结构

```text
frontend/   Vue 3 前端：家长端、机构端驾驶舱、分屏演示页、知识库管理后台
backend/    FastAPI 后端：实时通道、决策路由、模型网关、知识库存储、管理接口、测试
docs/       产品与工程规格、接口协议、评测记录、部署与验收文档
data/demo/  演示用虚构数据（机构知识库、课程、预置线索），可提交 git
scripts/    构建、验收、评测、部署与数据处理脚本
train/      小模型训练配置与实验记录（模型文件不入库）
deploy/     创空间部署、数据集与 Notebook 发布材料
```

## 文档索引

- 产品与工程规格：[`docs/spec.md`](docs/spec.md)
- WebSocket 消息协议：[`docs/ws-protocol.md`](docs/ws-protocol.md)
- 知识库设计：[`docs/knowledge-db.md`](docs/knowledge-db.md)
- 检索评测：[`docs/eval-retrieval.md`](docs/eval-retrieval.md)
- 管理后台接口与操作手册：[`docs/admin-api.md`](docs/admin-api.md)、[`docs/admin-guide.md`](docs/admin-guide.md)
- 小模型标注规范与训练方案：[`docs/labeling-guide.md`](docs/labeling-guide.md)、[`docs/training-plan.md`](docs/training-plan.md)
- 项目决策记录与红线：[`HZ.md`](HZ.md)

## 当前状态与说明

- 本项目处于**展示 / 演示阶段**，面向评委与面试官演示，优先保证视觉效果与演示稳定，不追求功能完整。
- 仓库内机构、学员、价格与经营数据均为**虚构演示数据**；页面已标注「演示环境，请勿输入真实手机号」与「AI 生成内容」。
- 密钥一律从环境变量读取，不写入仓库；真实业务数据不提交 git。
- 正式对外使用前待补：驾驶舱登录与权限分级、操作记录、固定地址的推理服务等，见 `HZ.md` 待办事项。
