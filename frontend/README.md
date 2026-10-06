# frontend/

Vue 3 前端源码（Vite + Tailwind CSS + Pinia + ECharts）。

## 放什么
- 家长端（Kiosk）：对话流、教练方案卡、快捷气泡、留资与预约体验课
- 机构端（Cockpit）：线索队列、学情画像、BANT 雷达、攻单建议、对话同步流
- 分屏演示页（DemoHarness）：左侧家长端平板模拟器，右侧机构端驾驶舱
- 知识库管理（`/admin`，以及演示页、驾驶舱顶部的「知识库管理」切换）：盲区补录、资料管理、资料导入（上传 → 解析 → 审核入库），需要管理密钥。代码在 `src/components/admin/`、`src/stores/admin.js`；教务操作见 `docs/admin-guide.md`，接口见 `docs/admin-api.md`

## 规则
- 打包输出到 `backend/app/static/`，不要手动修改打包产物，打包产物不提交 git
- 不在前端存放任何密钥
- 页面提示"演示环境，请勿输入真实手机号"，并标注"AI 生成内容"
- 状态按会话分别保存，切换线索时不能互相覆盖
