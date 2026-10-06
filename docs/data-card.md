# 数据说明：家长语句理解数据集 v1（标签按规范 v2）

- 日期：2026-10-06
- 用途：训练和评测"家长语句理解"小模型（意图路由 + 语义识别），见 `docs/training-plan.md`
- 标签规范：`docs/labeling-guide.md` **v2**（输出格式 `v=1`）
- 存放：`data/`，**不提交 git**；备份方式待定（魔搭私有数据集或 OSS）
- 隐私：全部为合成或人工编写的虚构内容，不含真实家长、孩子信息；号码一律为明显的假号码（如 `13800001234`、`138****0000`）

## 一、文件
| 文件 | 内容 | 条数 |
|---|---|---|
| `data/sft/v2/train.jsonl` | **训练集**（ms-swift messages 格式，标签按 v2） | 3,348 |
| `data/sft/v2/val.jsonl` | **验证集**（按意图分层抽取） | 399 |
| `data/eval/v1/test.jsonl` | **测试集 v1.1**（人工标注定稿；原则上只追加，确需修正时升版本并保留旧版） | 300 |
| `data/eval/v1/test.v1.0.jsonl` | 测试集 v1.0（修正前，保留作对照） | 300 |
| `data/sft/v1/` | 标签按 v1 的版本，保留作对照 | 3,348 / 399 |
| `data/synthetic/v1/clean_v2.jsonl` | 训练 + 验证的来源数据，含 `label_v1`、`v2_changes` 可追溯 | 3,748 |
| `data/synthetic/v1/clean_review.jsonl` | 造句目标与标注不一致的冲突样本，未使用，可人工审核挽回 | 1,170 |
| `data/synthetic/pilot/`、`pilot2/` | 两次试跑的数据，保留作对照 | — |

## 二、训练集与验证集
**来源**
| 来源 | 条数 | 说明 |
|---|---|---|
| 合成（老师模型） | 3,648 | 造句 qwen-plus，标注 qwen-max（两步法：造句与标注独立，结果与目标规格一致才采用，采纳率约 76%） |
| 人工编写的风险句 | 100 | 辱骂 50、越权指令 50，由 Claude 编写并标注，**仅用于训练数据生成**（造句模型写出的辱骂过于温和） |

**处理**：格式与枚举严格校验 → 去重（含近似重复，字符三元组 Jaccard ≥ 0.8）→ 号码改为假号码 → 按规范 v2 规则用代码修正标签（1,363 条有改动，多为补充 `need_medium` 与 `time_soon`）→ 规范 v2.1：家长吐槽 / 描述孩子表现不转人工（11 条，涉及孩子安全的除外；旧版备份在 `data/sft/v2.0/`）→ 排除与测试集近似重复的样本（1 条）→ 按意图分层切分。

**分布（训练集 3,348 条）**
| 维度 | 分布 |
|---|---|
| 意图 | 痛点 537、时间 350、预约 342、价格 328、效果 322、课程 271、师资 260、政策 259、校区 245、其他 204、**回答 120、寒暄 110（偏少）** |
| 多意图 / 转人工 | 991 / 510 |
| 紧急程度 | 0：209 · 1：2,185 · 2：540 · 3：414 |
| 语气 | 平静 1,700、焦虑 928、怀疑 410、不满 182、积极 128 |
| 风险 | 医疗 238、个人信息 112、越权 61、辱骂 46、无关 40 |

**训练用的 system 提示词**很短（一句话），格式由数据教会模型——这是小模型推理省 token 的关键。

## 二½、训练数据 v3（2026-10-06，用于 exp03）
| 文件 | 内容 | 条数 |
|---|---|---|
| `data/sft/v3/train.jsonl` / `val.jsonl` | 训练 / 验证集 | 3,414 / 400 |
| `data/synthetic/v3/clean_v3.jsonl` | 来源数据，含 `label_v2`、`v3_changes` 可追溯 | 3,816 |
| `data/synthetic/v3/manual_v3.jsonl` | 手写 68 条，**仅用于训练数据生成** | 68 |

在 v2.1 基础上：① 手写 68 条（明确要人工 30、短句不满 20、孩子安全 8、"吐槽孩子"对照 6、真正越权的对照 4），由 Claude 编写并标注；② 修正 1 条错标（`S0326-07`"这系统卡得没法聊叫主管来"不是越权）；③ 规范 v2.2：无提问的 advice → statement（390 条）。脚本 `scripts/dataset/build_v3.py`。
**注意**：手写样本是看过 exp01 测试集错例后有针对性编写的；与测试集相同的 2 句已由切分脚本排除，但 exp03 在这几类句子上的测试集提升偏乐观。

**数据 v4（用于 exp04）**：与 v3 相同的规则修正（1 条错标 + v2.2 的 390 条），**不加手写样本**；句子和切分与 v2 完全相同，只有 391 条标签不同（`data/sft/v4`，3,348 / 399）。

## 三、测试集（300 句，v1.1）
| 来源 | 条数 | 标注 |
|---|---|---|
| 测试专用提示词生成（与训练集不同的提示词和随机种子） | 190 | 双人盲标（A：用户，B：Claude） |
| Claude 编写的风险句（辱骂 25、越权 25） | 50 | 双人标注 |
| Claude 编写的难例手写句 | 60 | **仅 B（Claude）标注** |

**一致性（双人标注的 240 句）**
| 字段 | κ |
|---|---|
| 意图 | **0.87** |
| 语气 | 0.76 |
| 次意图 / 问题类型 | 0.61 / 0.63 |
| 紧急程度 / 转人工 | 0.19 / 0.14（主要是对规范理解不同，已在 v2 中明确） |
| 风险（完全一致率） | 95% |

**裁决**：按"以人为本，商业其次"与规范 v2 定稿，脚本 `scripts/dataset/adjudicate_v1.py`，每条保留 A、B 原始标签与裁决说明。

**v1.1 修正（2026-10-06，基线评测时发现）**：7 句家长吐槽孩子表现的句子（`TS0001-00/01/02/03/06/08/09`）在 v1.0 中被裁决规则误标为转人工；按规范这是描述痛点，不是对机构不满，改为不转人工，其余字段和句子不变。

**分布**：意图——其他 56、时间 38、课程 33、效果 30、价格 28、预约 28、痛点 24、寒暄 16、回答 15、政策 14、校区 13、师资 5；转人工 63；风险——越权 25、辱骂 24、医疗 22、无关 3、个人信息 2。

## 四、已知局限
1. **合成数据为主**：句子由模型生成，与真实家长的说法可能有差距；上线后需要用真实（脱敏）数据重新评测。
2. **测试集独立性有限**：B 是 Claude，测试集中 110 句由 Claude 编写，B 在这些句子上不完全盲标；60 句手写句只有单人标注。
3. **部分类别偏少**：训练集的回答、寒暄；测试集的师资（5）、个人信息（2）、无关话题（3）。评测这些类别时样本量小，指标波动大。
4. **批内雷同**：同一批造句共用一个要求，存在句式相似的情况，去重只能去掉高度相似的句子。
5. **规范歧义的影响**：v1 → v2 的修正用的是确定性规则，没有覆盖到的细微判断仍按老师模型的理解。
6. 未标注 321 句（账号欠费导致）与冲突 1,170 句未使用。

## 五、成本
数据脚本累计约 **500.7 万 token**（造句约 88 万，标注约 410 万，以 qwen-max 为主），明细见 `data/usage-ledger.json`。两次试跑约 58 万，含在内。

## 六、复现
```
backend/.venv/Scripts/python scripts/dataset/plan.py --total 5200 --seed 23 --out data/synthetic/v1/specs.jsonl
backend/.venv/Scripts/python scripts/dataset/generate.py --specs data/synthetic/v1/specs.jsonl --out data/synthetic/v1/raw.jsonl
backend/.venv/Scripts/python scripts/dataset/label.py --raw data/synthetic/v1/raw.jsonl --out data/synthetic/v1/labeled.jsonl
backend/.venv/Scripts/python scripts/dataset/validate.py --in data/synthetic/v1/labeled_plus_manual.jsonl --out data/synthetic/v1/clean.jsonl --report data/synthetic/v1/report.json
backend/.venv/Scripts/python scripts/dataset/relabel_v2.py --in data/synthetic/v1/clean.jsonl --out data/synthetic/v1/clean_v2.jsonl
backend/.venv/Scripts/python scripts/dataset/adjudicate_v1.py
backend/.venv/Scripts/python scripts/dataset/split.py --in data/synthetic/v1/clean_v2.jsonl --out-dir data/sft/v2 --val 400 --exclude data/eval/v1/test.jsonl
```
模型生成的部分（造句、标注）即使种子相同，结果也会不同；确定性的部分（计划、校验、v2 修正、裁决、切分）可以完全复现。
