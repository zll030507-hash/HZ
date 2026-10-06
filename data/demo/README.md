# data/demo/

演示用的虚构数据。**本目录可以提交 git。**

## 放什么
- `knowledge-base.json`：澄星青少年成长中心知识库 v1.0.0（虚构机构，由用户提供，原样保存）：老师、课程、价格、校区、政策、问答。**演示中的机构数据都以它为准**；后端启动时导入 SQLite，导入规则见 `docs/knowledge-db.md`
- `kb-triggers.json`：知识库检索触发词（按资料编号列出；家长的话包含某个词就强匹配到该资料）。只按检索评测集调参集的错题补充；修改后重启后端自动重新导入
- `kb-codes.json`：知识库编号登记表（问答按原文、校区按名称登记编号，换版时顺序变了也不会错位）。新问答 / 新校区由 `scripts/check_kb.py` 提示后登记；已登记的编号不要改
- `catalog-config.json`：家长端卡片配置（方案卡默认老师和课程、体验课说法、价格卡展示的优惠规则、时间偏好）
- `catalog.json`：家长端卡片数据快照（品牌、方案卡、价格明细、时间偏好），与 `GET /api/catalog` 相同，供后端不可用时离线兜底。**不要手工修改**，用 `scripts/build_catalog.py` 生成
- `chat-script.json`：家长端剧本（模型不可用时的兜底回复）与攻单建议
- 预置线索（`leads.json`、`lead-details.json`）：A、B、C 各级各有几条，页面一打开就能看到线索队列
- `overview.json`：全盘看板的演示基数
- `acceptance/`：全流程验收用的测试文件 `autumn-handbook.pdf`（由同目录的 `autumn-handbook.html` 用浏览器打印生成）。**故意**写了金额、"全市最好""保证 4 周内提高"和演示号码，用来检验资料导入的审核规则，**不能当作演示文案使用**

## 规则
- 全部虚构，不得使用真实的家长、孩子、教练信息
- 手机号使用明显的示例号码
- 文案中的机构名、课程、老师、价格、体验课规则必须与 `knowledge-base.json` 一致；不写具体上课时段和剩余名额（排课以实时接口为准），不承诺效果（`backend/tests/test_catalog.py` 会检查）
