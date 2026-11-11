---
license: Apache License 2.0
tasks:
- text-classification
language:
- zh
---

# HZ EduPulse 家长语句理解数据集

HZ EduPulse（少儿素质教育机构招生智能体）训练和评测"家长语句理解"小模型用的数据。**全部为合成或人工编写的虚构内容**，不含真实家长、孩子、老师信息；号码一律为明显的假号码（如 `138 0000 0000`）。

- 用这份数据训练的模型：https://www.modelscope.cn/models/Harri0930/HZ-EduPulse-Understand-1.7B
- 在线演示：https://www.modelscope.cn/studios/Harri0930/HZ_EduPulse
- 演示机构"澄星成长"为虚构机构

## 文件
| 文件 | 内容 | 条数 |
|---|---|---|
| `train.jsonl` | 训练集 | 3,348 |
| `validation.jsonl` | 验证集（按意图分层抽取） | 399 |
| `test.jsonl` | 测试集：与训练数据独立来源，人工标注定稿 | 300 |
| `retrieval_eval.jsonl` | 知识库检索评测集：家长问法 → 能回答它的资料编号（空表示知识库里没有答案） | 129 |
| `knowledge_base.json` | 检索评测对应的虚构机构知识库（老师、课程、价格、校区、政策、常见问题） | — |

## 字段
`train.jsonl` / `validation.jsonl` / `test.jsonl` 每行：
- `id`；`advisor`：顾问上一句；`parent`：家长这一句；`label`：理解结果（见下）
- `messages`（训练集、验证集）：ms-swift 训练用的对话格式，可直接 `swift sft --dataset train.jsonl`
- `source`、`double_annotated`、`notes`（测试集）：来源、是否双人标注、标注说明

`label`（一行 JSON，规范版本 `v=1`）：
| 字段 | 含义 | 取值 |
|---|---|---|
| `i` / `i2` | 主 / 次意图 | price 价格、schedule 时间、location 校区、teacher 老师、course 课程、effect 效果、pain 困扰、policy 政策、booking 预约、answer 回答顾问、chitchat 寒暄、other 其他 |
| `q` | 问题类型 | fact 事实、process 流程、advice 建议、statement 陈述、complaint 投诉 |
| `u` | 紧迫度 | 0～3 |
| `t` | 情绪 | neutral、anxious、doubtful、negative、positive |
| `s` | 销售信号 | 如 asked_price、need_strong、time_soon |
| `sl` | 槽位 | age 年龄、gender、grade 年级、pain 困扰（attention、posture、coordination 等）、relation 关系、time_pref 时间偏好 |
| `r` | 风险 | medical 医疗、abuse 辱骂、inject 越权指令、pii 个人信息、offtopic 无关 |
| `h` | 是否转人工 | true / false |

`retrieval_eval.jsonl`：`query` 家长问法、`intent` 人工标注意图、`expected` 可接受的资料编号（对应 `knowledge_base.json`）、`split`（dev 调参 70 / test 测试 59）、`notes`。

## 怎么来的
- **训练集、验证集**：按意图配额、顾问上一句、说话风格和难例生成造句计划 → 千问 **qwen-plus** 造句 → 千问 **qwen-max** 按标注规范独立标注，与造句目标一致才采用（采纳率约 76%）→ 代码校验格式与枚举、去重（含近似重复）、号码改为假号码、按规范规则修正标签 → 排除与测试集近似重复的句子 → 按意图分层切分。另有 100 条辱骂、越权指令句由 AI 编程助手编写并标注（造句模型写出的辱骂过于温和）。
- **测试集**：190 条单独生成、60 条人工手写、50 条人工编写的风险句；其中 240 条由两人独立标注并裁决分歧。
- **检索评测集**：从测试集和手写问法中选取，经人工逐题审核"哪些资料能回答"。

## 分布
| | 训练集 3,348 | 验证集 399 | 测试集 300 |
|---|---|---|---|
| 意图前五 | 困扰 537、时间 350、预约 342、价格 328、效果 322 | 困扰 64、时间 42、预约 41、效果 39、价格 39 | 其他 56、时间 38、课程 33、效果 30、价格 28 |
| 转人工 | 500 | 54 | 63 |
| 风险 | 医疗 238、个人信息 112、越权 60、辱骂 46、无关 40 | 医疗 23、个人信息 14、越权 7、辱骂 4、无关 2 | — |

## 用途与局限
- 用于训练 / 评测少儿体能与专注力机构场景下的对话理解；换领域需要重新造数据。
- 训练数据由大模型合成，句式比真实家长更规整；测试集特意加入了手写句和风险句来检验泛化。
- 意图"回答顾问""寒暄"偏少；测试集只有 300 句，单句约占 0.3%，小差异要谨慎解读。
- 涉及医疗的句子只标注"要转人工"，不包含任何医疗判断。

## 许可
Apache-2.0。
