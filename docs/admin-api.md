# 知识库管理后台 · 接口与设计参考

机构教务维护知识库用的后台（2026-10-06 完成，分 7 个阶段，每阶段经用户确认）。给开发看；教务操作见 `docs/admin-guide.md`，验收记录见 `docs/admin-acceptance.md`。

| 模块 | 后端 | 前端 | 测试 |
|---|---|---|---|
| 鉴权 | `app/core/admin_auth.py` | `stores/admin.js`（密钥只放 sessionStorage） | `tests/test_admin_api.py` |
| 资料、盲区、候选推荐 | `app/routers/knowledge.py`、`app/services/storage_service.py`、`app/services/kb_rules.py` | `components/admin/EntityTable.vue`、`EntityEditor.vue`、`GapPanel.vue`、`GapActions.vue` | `test_admin_api.py`、`test_storage.py` |
| 上传 | `app/routers/uploads.py`、`app/services/upload_service.py` | `UploadPanel.vue` | `test_uploads.py` |
| 解析与审核 | `app/services/parse_service.py` | `UploadResult.vue` | `test_parse.py` |
| 草稿入库 | `app/routers/drafts.py`、`app/services/draft_service.py` | `DraftPanel.vue` | `test_drafts.py` |
| 全流程验收 | `scripts/acceptance/full_flow.py` | — | 免费模式 / `--live` |

## 一、鉴权
- 管理密钥放在环境变量 `ADMIN_KEY`（**不写进任何文件**），至少 16 位；请求头 `X-Admin-Key` 与之相同才能操作（`hmac.compare_digest`）。
- 没有设置或不足 16 位：管理功能整体关闭，所有管理接口 **503**；密钥缺失或错误：**401**。
- `test_every_admin_route_requires_key` 从接口文档列出全部 `/api/knowledge/*` 接口（目前 26 个），逐个确认不带密钥、密钥错误都是 401；新增接口忘了加鉴权时这个测试会失败。
- 生成密钥（PowerShell，设为 Windows 用户环境变量，不显示在屏幕上）：
  ```
  [Environment]::SetEnvironmentVariable('ADMIN_KEY', [Convert]::ToBase64String((1..24 | % {Get-Random -Max 256})), 'User')
  ```
  已经打开的终端读不到新设置的用户变量（见 HZ.md 常见陷阱）。
- 家长端、驾驶舱的接口（`/ws/app`、`/api/catalog`、`/api/llm/status`）不需要密钥。
- 页面：第一次进入时输入，只存在当前标签页（sessionStorage），关闭即清除；返回 401 时自动清除并回到输入界面。

## 二、资料
| 方法与路径 | 作用 | 说明 |
|---|---|---|
| `GET /api/knowledge/entities` | 列表 | `category`（org / campus / coach / course / policy / faq）、`is_active`、`origin`（file / admin_edited / admin_new）、`q`（名称、编号、正文）、`limit`（1～100）、`offset`；按编号排序。返回 `{items, total}` |
| `GET /api/knowledge/entities/{id}` | 详情 | 含价格 `attrs.pricing`、文件触发词 `file_questions`、后台触发词 `admin_questions`、来源 `origin` |
| `POST /api/knowledge/entities` | 新增 | 来源"后台新增"；编号重复 409 |
| `PUT /api/knowledge/entities/{id}` | 修改 | 只改传入的字段。修改来自文件的资料**内容**后来源变为"后台改过"，之后文件同步不再覆盖内容；只改后台触发词、上下架不算修改内容 |
| `POST …/{id}/deactivate`、`…/{id}/activate` | 下架 / 上架 | 家长端立即生效 |
| `DELETE …/{id}` | 删除 | 只能删后台新增的；来自文件的只能下架（否则下次同步会被恢复），409 |
| `GET /api/knowledge/search?q=&k=` | 候选推荐 | 关联盲区、合并草稿时用；和家长端同一套检索，仅内部可见的也列出（`public: false`）；不记盲区 |

- **修改立即生效**：家长端检索（同一事务内重建检索切片）、`/api/catalog`（方案卡、价格卡）、回复模型提示词。方案卡配置的课程被下架时自动改用第一门有价格的在售课程。
- **同步规则**（文件与后台）：资料标明来源；启动时按文件指纹判断知识库文件是否变化，按编号逐条同步：来自文件的按文件更新，后台改过的内容以后台为准、触发词仍合并文件的，后台新增的不动。详见 `docs/knowledge-db.md`。

## 三、盲区
家长问了知识库答不上、最终用了兜底话术（"这个问题我记下了"）的知识类提问，记入盲区表，驾驶舱"知识库未命中预警"实时出现（`misses.update`）。

| 方法与路径 | 作用 | 说明 |
|---|---|---|
| `GET /api/knowledge/gaps` | 列表 | `status`（open 默认 / resolved / all）、`limit`、`offset`；按次数、最近时间排序 |
| `POST /api/knowledge/gaps/{id}/answer` | 写答案 | `answer`（必填）、`label`（分类，显示在出处里，默认"后台补录"）、`question`（默认家长原话；超过 50 字必须改写）、`extra_questions`（最多 10 条）。生成后台新增问答，编号 `FA-` + 问题原文生成的 6 位；问法含问题、家长原话、补充问法；盲区标为已解决（同一事务） |
| `POST /api/knowledge/gaps/{id}/link` | 关联已有资料 | `entity_id`。家长原话加为后台触发词（不算修改内容）；资料必须在售，问法不超过 20 条 |
| `POST …/{id}/resolve`、`…/{id}/reopen` | 标为已解决 / 重新打开 | |
| `DELETE /api/knowledge/gaps/{id}` | 忽略 | 删除 |

- `answer`、`link` 返回 `{entity, also_answered}`：其他待处理盲区里现在也能答上的，只提示。
- 处理后向所有在线驾驶舱推送最新盲区。已解决的不能再补录或关联（409）；答案、问法里不能写金额（422）。
- 同一问题已有问答时写答案返回 409，`detail` 为 `{message, existing}`（那条问答的 entity_id、code、name 等）；页面据此提供「改为关联」（候选第一位）和「去资料管理修改答案」。其余 409 的 `detail` 是字符串。
- **关联后一定答得上**：家长端按意图限定资料类别检索，限定范围内查不到时，如果家长原话整句命中某条资料的触发词（完整出现且占原话双字词 ≥ 80%，`storage_service.trigger_match`），不限类别用它回答。实测问题：「有停车位吗」被判为校区类，关联到政策类的「停车规则」后仍答不上。

## 四、资料导入
流程：上传（免费）→ 解析与审核（解析收费）→ 人工逐条入库（免费）。

### 1. 上传
- `POST /api/knowledge/uploads`：表单字段 `files`，一次多个。返回 `{batch_id, results, usage}`，逐个说明：成功 `{name, ok: true, file}`；不收 `{name, ok: false, error}`；重复 `{…, duplicate: true, file}`。
- `GET /api/knowledge/uploads?status=`：新的在前；每项带 `parsing`（正在解析）、`drafts`（待处理草稿数）；`usage` 为已用 / 上限字节数。
- `DELETE /api/knowledge/uploads/{id}`：删除记录、草稿和磁盘文件（含识别原文）；正在解析的不能删（409）。
- 类型：PDF、PPTX、PNG、JPG/JPEG（旧版 `.ppt` 提示另存为 `.pptx`）；核对文件头（PDF `%PDF-`、PNG / JPG 文件头、PPTX 必须是含 `ppt/presentation.xml` 的压缩包，只读目录不解压）。
- 限制：单个 20 MB（边复制边计数）、一次 10 个（422）、目录总量 200 MB；请求体超过 10 × 20 MB 直接 413。Starlette 先把请求收进临时文件，单个超限在复制时发现，临时文件在请求结束时删除。
- 存放：`data/kb-uploads/批次号/随机名.扩展名`（不进 git；`KB_UPLOAD_DIR` 可改）。磁盘上不用原文件名（防 `../`），原文件名清洗后只用于显示；按 SHA-256 去重。

### 2. 解析与合规审核
- `GET …/uploads/{id}/estimate`：预计调用次数和 token、能否解析（不调用模型）。
- `POST …/uploads/{id}/parse`：202，后台进行；读不出文字的直接标"解析失败"并 422；额度不够、模型不可用、正在解析 409；已入库 / 已放弃的文件不能重新解析。重新解析替换这个文件未处理的草稿。
- `GET …/uploads/{id}/result`：识别原文（已打码，最多 2 万字）和全部草稿。
- 流程：取出文字（PDF `pypdf` 逐页、PPTX `python-pptx` 读文本框 / 表格 / 备注，免费；图片 `qwen-vl-ocr` 只转写）→ 手机号、身份证号、邮箱打码 → `qwen-plus`（温度 0）整理成草稿（只用原文信息，没写的字段留空；活动、须知归为问答或政策；顺带提到的老师、校区不单独成条），按资料格式校验，输出不是合规 JSON 重试一次 → 代码审核。原文存在文件旁边（`.txt`）。
- 不支持：扫描版 PDF、有密码的 PDF、幻灯片里嵌的图片；图片超过 10 MB。图片整张发给视觉模型，图片里的号码无法事先打码。
- 费用控制：先看预计用量再确认；与家长对话共用每日上限（`LLM_DAILY_TOKENS`），至少给家长对话留 3 万（`RESERVE_TOKENS`），每段提取前都重新检查；每个文件最多 10 次调用，超出部分不提取并写进说明。
- 模型网关只新增 `KB_OCR`（`qwen-vl-ocr`，60 秒）、`KB_EXTRACT`（`qwen-plus`，温度 0，90 秒），可用 `LLM_MODEL_KB_OCR`、`LLM_MODEL_KB_EXTRACT` 替换；原有任务、熔断、预算逻辑不变。

**审核规则**（代码规则，免费、可复现；只标问题不改写；金额和价格规则与资料管理保存时同一套 `kb_rules.py`）：

| 规则 | 级别 | 说明 |
|---|---|---|
| 文字里写了金额 | 必须处理 | 价格填到价格字段（9.9 元体验课除外） |
| 价格格式不对 | 必须处理 | 单次价、课包次数、课包价必须是正整数（分） |
| 承诺效果 | 必须处理 | 治好、根治、保证……提高（中间最多隔 12 个字）、立竿见影…… |
| 医疗说法 | 必须处理 | 沿用对话的医疗词表 |
| 绝对化用语 | 提醒 | 最好、第一（"第一次课"不算）、顶级、唯一、国家级、100%…… |
| 原文里找不到的数字 | 提醒 | 草稿里的数字和价格（换算回元）按完整数字和原文比对（"8" 不算在 "1680" 里） |
| 可能重复 | 提醒 | 草稿名称检索现有资料 ≥ 0.6，标出编号，供合并 |
| 相关资料 | 提醒 | 名称 + 正文检索现有资料 ≥ 0.4（最多 3 条，不含"可能重复"那条）；实测相关的 ≥ 0.4、无关的 ≤ 0.25 |
| 正文为空 | 提醒 | 问答、政策、校区 |

整个文件只提一次的（写在文件说明里）：原文里有个人信息（已打码）；原文里有绝对化 / 承诺 / 医疗说法（草稿里可能被模型略去）。

### 3. 草稿入库
| 方法与路径 | 作用 | 说明 |
|---|---|---|
| `GET /api/knowledge/drafts/{id}` | 详情 | 含审核问题、默认编号 `default_code` |
| `PUT /api/knowledge/drafts/{id}` | 修改 | 请求体同新增资料（编号不用填，出处沿用）；保存后重新审核 |
| `POST …/{id}/import` | 新建入库 | `{code?, active?}`；编号默认 `IM-` + 草稿编号生成的 6 位；`active: false` 先不上架。来源"后台新增"，`attrs.importedFrom` 记下来源，出处"导入·文件名·第几页" |
| `POST …/{id}/merge` | 合并 | `{entity_id, mode}`：`questions` 只加问法（问答类连同问题本身加为后台触发词，内容和来源不变）；`replace` 用草稿替换标题、标签、适龄、风格、正文，`attrs` 用草稿的覆盖（出处不变），问法合并，`attrs.mergedFrom` 记下来源，来自文件的变为"后台改过"；名称和类别保留目标的 |
| `POST …/{id}/discard`、`…/{id}/restore` | 放弃 / 撤销放弃 | 已入库的不能撤销 |

- **把关**：入库和替换内容时后端**重新审核一次**，还有"必须处理"的问题就 409；只加问法时只查问法里的金额。"提醒"不拦，页面入库前再列一遍。**不做一键入库**（模型会编造文字内容，要逐条看）。
- 入库 / 合并返回 `{entity, draft, also_answered, related}`：`related` 是内容相关的其他资料（按入库后的内容检索），页面每条带「去修改」——合并替换后其他资料里的旧说法不会自动改。
- 文件状态：草稿全部处理完后，有入库的"已入库"，全部放弃的"已放弃"；撤销放弃时改回"已解析"。
- 撤销入库：新建的到资料管理删除；替换过的用 `scripts/reset_demo_kb.py` 恢复为文件版本（没有版本历史）。

## 五、家长端回答规则中与后台相关的部分
- 价格类提问命中的资料与价格无关（不是课程、出处不在"价格"栏目下，如导入的"发票规则"）时，只用资料回答，不挂价格卡。实测问题：小模型把"能开发票吗"判为价格意图。
- 意图为"其他"的事实 / 流程类提问不限类别检索，查不到记盲区；带"与业务无关"标记的不记。
- 完整规则见 `docs/knowledge-db.md` 第四节、`docs/ws-protocol.md`。

## 六、数据库
SQLite `data/edu_business.db`（版本 9）。本后台新增：版本 6 资料来源与两类触发词；版本 7 `kb_uploads`；版本 8 `kb_drafts`；版本 9 草稿 `entity_id`（入库后对应的资料）。合并时资料修改和草稿状态在同一事务里提交（`storage_service._update_entity`）。

## 七、校验与错误码
- 价格：`attrs.pricing` 的单次价、课包次数、课包价必须是正整数（分），至少一个课包；私教价格同样校验。
- 文字里不能写金额（名称、标题、适龄、风格、正文、标签、触发词），9.9 元体验课除外。常见问法 / 触发词最多 20 条。

| 状态码 | 含义 |
|---|---|
| 202 | 已开始解析（后台进行） |
| 401 | 管理密钥缺失或错误 |
| 404 | 资料 / 盲区 / 文件 / 草稿不存在 |
| 409 | 编号重复；删除来自文件的资料；盲区已解决；同一问题已补录过；资料已下架；问法已满；正在解析；额度不够或模型不可用；草稿已处理；还有必须处理的问题 |
| 413 | 上传的请求体过大 |
| 422 | 参数校验失败（价格、金额、必填字段、文件读不出文字等），`detail` 说明原因 |
| 503 | 管理功能未开启（没有设置 `ADMIN_KEY`） |

## 八、相关命令
- 换版检查：`backend/.venv/Scripts/python scripts/check_kb.py`（替换知识库文件后、重启后端前运行）
- 恢复为演示数据：`backend/.venv/Scripts/python scripts/reset_demo_kb.py [--drop-admin-new]`
- 全流程验收：`backend/.venv/Scripts/python scripts/acceptance/full_flow.py`（免费）；`--live` 调真实模型（约 3,000～5,000 token，先征得同意）

## 九、已知限制
见 `docs/admin-acceptance.md` 第四节。
