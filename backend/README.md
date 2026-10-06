# backend/

FastAPI 后端。

## 现有文件
| 文件 | 作用 |
|---|---|
| `app/main.py` | 入口：托管前端（History 模式兜底）、卡片数据 `GET /api/catalog`、排查通道 `/ws` 和排查页 `/probe` |
| `app/realtime.py` | 应用通道 `/ws/app`：房间、频率限制、家长端与驾驶舱的联动时序（协议见 `docs/ws-protocol.md`） |
| `app/brain.py` | 每轮决策：理解（模型）→ 路由（代码）→ 回复（模板 / 知识库 / 剧本 / 模型）；知识类提问先查知识库，命中用资料回答（可润色语气、事实不变），查不到记盲区 |
| `app/understanding.py` | 家长语句理解：按 `docs/labeling-guide.md` 输出 8 个维度，Pydantic 校验 |
| `app/engine.py` | 剧本（兜底）与会话状态：维护实时线索、吸收模型理解结果 |
| `app/scoring.py` | BANT 计分规则：信号 → 四项分数 → 综合分与定级 |
| `app/core/llm_gateway.py` | 统一大模型网关：唯一导入模型 SDK 的文件；超时、熔断、每日预算、用量统计 |
| `app/core/privacy.py` | 个人信息脱敏 |
| `app/services/storage_service.py` | 知识库存储：SQLite 唯一数据源（实体、检索切片、会话记录、盲区问题），设计见 `docs/knowledge-db.md` |
| `app/services/catalog.py` | 家长端卡片数据（品牌、方案卡、体验课、价格明细、时间偏好），价格在这里由代码计算 |
| `app/services/kb_import.py` | 澄星知识库（`data/demo/knowledge-base.json`）→ 知识库实体：导入哪些部分、价格解析、可见性 |
| `app/schemas/knowledge.py` | 知识库数据模型（Pydantic） |
| `app/routers/knowledge.py` | 管理后台接口：资料、盲区、候选推荐 `/api/knowledge/...`（需要管理密钥，见 `docs/admin-api.md`） |
| `app/routers/uploads.py`、`app/services/upload_service.py` | 资料导入：上传（类型白名单、文件头核对、大小限制、去重） |
| `app/services/parse_service.py` | 资料导入：解析（PDF / PPTX / 图片）、整理成资料草稿、合规审核 |
| `app/routers/drafts.py`、`app/services/draft_service.py` | 资料导入：草稿审核入库（新建 / 合并 / 放弃） |
| `app/services/kb_rules.py` | 资料内容规则（价格格式、文字里不能写金额），管理接口与导入审核共用 |
| `app/core/admin_auth.py` | 管理密钥鉴权（环境变量 `ADMIN_KEY`） |
| `app/services/kb_check.py` | 换版检查（`scripts/check_kb.py` 调用） |
| `app/probe/` | 连通性排查页（长期保留） |
| `tests/` | 自动化测试 |

## 环境变量
| 变量 | 说明 | 默认 |
|---|---|---|
| `DASHSCOPE_API_KEY` | 百炼 API Key；不设置时模型不可用，全部走剧本 | 无 |
| `LLM_MODEL_EXTRACTION` / `LLM_MODEL_CONSULTATION` | 理解 / 回复使用的模型 | `qwen-turbo` / `qwen-plus` |
| `LLM_DAILY_TOKENS` | 全站每日 token 上限，用完当天改用剧本 | 100000（暂定） |
| `LLM_TIMEOUT` | 单次调用超时（秒） | 8 |
| `LLM_ENABLED` | 设为 0 可临时关闭模型 | 1 |
| `EDU_DB_PATH` | 知识库数据库位置（测试时指向临时目录） | `data/edu_business.db` |
| `CHAT_RETENTION_HUMAN_DAYS` / `CHAT_RETENTION_FOLLOWUP_DAYS` / `CHAT_RETENTION_HIGH_DAYS` / `CHAT_RETENTION_OTHER_DAYS` | 会话原文保存天数：需要人工处理 / 留资或预约 / 达到过 A 级 / 其他（见 `docs/knowledge-db.md` 第二节） | 30 / 30 / 14 / 7 |
| `ADMIN_KEY` | 管理后台密钥（至少 16 位）；不设置时管理功能关闭 | 无 |
| `KB_MISS_THRESHOLD` | 检索最高分低于此值时转人工并记为知识盲区（按 `docs/eval-retrieval.md` 选定） | 0.20 |
| `KB_UPLOAD_DIR` | 资料导入的文件存放目录（测试时指向临时目录） | `data/kb-uploads` |
| `LLM_MODEL_KB_OCR` / `LLM_MODEL_KB_EXTRACT` | 资料导入：识别图片文字 / 整理资料草稿使用的模型 | `qwen-vl-ocr` / `qwen-plus` |
| `SMALL_MODEL_URL` / `SMALL_MODEL_KEY` | 自训练理解模型（vLLM 服务地址，以 `/v1` 结尾；访问密钥）。不设置时理解用千问 | 无 |
| `SMALL_MODEL_NAME` / `SMALL_MODEL_TIMEOUT` / `SMALL_MODEL_ENABLED` | 小模型的服务名 / 超时（秒，超时退回千问）/ 设为 0 临时关闭 | `eduvision-understand` / 1.5 / 1 |

查看模型状态与用量：`GET /api/llm/status`（不含密钥和对话内容）。家长端卡片数据：`GET /api/catalog`。

## 以后会加入
- LangGraph 编排（流程出现分支和循环时再引入）
- Dockerfile
- 管理后台的账号与权限、操作记录（见 `docs/admin-acceptance.md` 已知限制）

## 常用命令（在 backend/ 目录下）
```
python -m venv .venv
.venv/Scripts/python -m pip install -r requirements-dev.txt
.venv/Scripts/python -m pytest -q                                   # 运行测试
.venv/Scripts/python -m uvicorn app.main:app --port 8000            # 启动（需先在 frontend/ 运行 npm run build）
```

## 规则
- 只有 `app/core/llm_gateway.py` 可以导入模型 SDK
- 密钥从环境变量读取
- 分数和价格由代码计算，不交给模型
- 后端只接收打码后的手机号，完整号码不离开家长端页面
- `app/static/` 是前端打包产物，不手动修改，不提交 git
- 后端读取 `data/demo/` 中的演示数据；以后做 Docker 镜像时需要一并复制
- 课程、老师、价格参数以 SQLite（`data/edu_business.db`）为准；启动时按文件指纹从 `data/demo/knowledge-base.json`（澄星知识库）同步：来自文件的按文件更新，后台改过的以后台为准，后台新增的不动（见 `docs/knowledge-db.md`）。换知识库文件前先运行 `scripts/check_kb.py`，之后运行 `scripts/build_catalog.py` 更新前端离线快照
