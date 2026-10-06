# 📋 EduVision AI 双端协同智能体系统产品与工程完整规格说明书 (Full PRD & Engineering Spec)

---

## 一、 系统定位与演示形态架构

### 1.1 业务背景与系统价值
EduVision AI 是专为高客单价少儿素质教育机构（如少儿体能、专注力感统、音乐艺术等）打造的 **“前台低门槛留资转化 + 后台高情报实时跟进”** 双端协同 B2B SaaS 系统。
- **痛点对齐**：传统教育机构获客成本极高，线下展台与前台咨询多依赖人工销售，存在话术不统一、家长戒备心重、关键意图捕获滞后等痛点；现有通用客服机器人多为单轮纯文本问答，无法进行深层意图沉淀与动态界面促单。
- **核心闭环**：通过前台全屏沉浸流（Kiosk）消除家长戒备心并就地生成方案卡（Generative UI），后台智能情报舱（Cockpit）通过 WebSocket 毫秒级同步提取的画像与 BANT 评分，并在促单临界点自动生成《30秒极速攻单建议》，实现“公域前台吸引 → 意向无感透视 → 线下私域锁单”的商业闭环。

### 1.2 评委专属画中画演示布局 (Dual-Screen Simulator)
为消除黑客松在线评审中“多标签页切换对比”带来的割裂感，系统在前端封装了单页分屏模拟容器（`DemoHarness.vue`），评委仅凭一个在线链接即可同屏见证双端联动：

```text
┌────────────────────────────────────────────────────────────────────────────────────────┐
│  EduVision AI 评委全景演示工作台 (Dual-Screen Simulator)           🟢 WebSocket: Connected │
├────────────────────────────────────────┬───────────────────────────────────────────────┤
│ 📱 左侧 58%：家长端平板模拟器          │ 📊 右侧 42%：机构端实时作战大盘              │
│   · 拟物 iPad 硬件边框 (3:4/9:16)      │   · 实时线索监控队列 (Live Leads Pipeline)    │
│   · 全屏沉浸式对话流 (Zero Jump)       │   · 学情画像看板 (Slot Tracker Profile)       │
│   · Generative UI 嵌入式方案匹配卡     │   · BANT 四维量化意向动态雷达 (ECharts)       │
│   · 动态自适应快捷气泡 (Prompt Chips)  │   · 《30秒极速攻单建议》实时决策卡            │
│   · 原地留资与锁定体验课交互           │   · 双端对话实时同步复盘流                    │
└────────────────────────────────────────┴───────────────────────────────────────────────┘
二、 模块一：家长端深度规格（ParentPortal.vue）家长端模拟部署于线下展位或机构大厅的 iPad 触控交互一体机（Kiosk），严格遵守“零跳转、流式自适应、低决策门槛”的交互标准。2.1 界面布局与视觉规范外壳层：采用 Tailwind CSS 构建高拟真 iPad 边框（深空灰哑光边框、顶部前置摄像头传感器、微弱立体投影效果），固定纵横比，内部区域支持触控惯性滚动。顶部轻量状态栏：机构品牌标牌：“EduVision · 青少年体能与专注力成长中心”。在线顾问标识：绿色呼吸动效 + “AI 首席咨询顾问小智已接入”。交互辅助键：[🔈 语音播报 开/关]、[🔄 重置场景]（一键重置会话与画像数据，便于反复点测）。中央沉浸对话流：纵向自适应瀑布流排列，新消息平滑向上平移贴底。顾问气泡（左侧）：柔和浅灰底色，配亲和力教育顾问头像。家长气泡（右侧）：主题深蓝渐变底色，右对齐展示。2.2 生成式 UI 嵌入式方案卡（Generative UI）当对话流识别到孩子的学情特征后，系统原地在气泡下方挂载结构化方案卡组件，杜绝大段纯文本：组件命名：CoachSolutionCard.vue触发阶段：LangGraph 状态机推进至 VALUE_ANCHORING（价值锚定）阶段。卡片内容区段：主课名师画像：展示教练高清证件照、带教年限（如“7年少儿体能实战经验”）、官方资质认证徽章（如“国家一级体适能训练师”、“少儿专注力纠偏持证导师”）。教学风格标签组：展示 3 个特征标签（如 [趣味启发型] [动作专注力纠偏] [高亲和力]）。针对性训练方向：依据识别到的痛点生成 2 行定制方案（如：针对上课易走神，设置“20分钟节律动作感知 + 15分钟声光反应灯专项抗干扰训练”）。低阻力留资交互器：划线参考原价 ￥298，突出醒目的限时体验特惠价 ￥9.9。输入控件：仅留 1 个“手机尾号 / 手机号”单行输入框，占位符提示“仅用于确认周末排期”。动作触发：点击 [立即锁定周末体验名额] 按钮。状态反馈机制：输入提交后，卡片就地变更为带有绿色校验徽标的“已锁定”成功卡片，不弹出模态弹窗，不刷新页面。2.3 底部交互控制台（Control Console）动态自适应快捷气泡 (Prompt Chips)：常驻于输入框上方，随大模型上下文动态下发 2~3 个快速点击按钮。阶段预设示例：初始引导：[7岁男孩·上课易分心]、[5岁女孩·体质较弱想锻炼]、[离我最近的校区地址]。方案呈现后：[张教练周末具体课表]、[长期报班的价格与折扣]、[是否支持未消费随时退]。评委点击任意气泡，文本自动进入输入框并触发发送，实现全程 0 打字跑通完整转化链路。常规文本输入框：支持评委自由键入定制化问题，回车或点击纸飞机按钮提交。三、 模块二：机构端深度规格（Cockpit.vue）机构端面向线下校区主管、前台教务与课程顾问（Course Consultant），作为实时研判与现场拦截转化的“作战中枢”。3.1 左侧：实时线索队列大盘（Live Leads Pipeline）动态排序：根据最后交互时间倒序排列活跃会话，当前正在输入的线索卡片边缘具备脉冲发光效果。三级意向快速定级（Tiering System）：🔴 A级 (高意向·临界促单)：触发方案卡、停顿查看超阈值或主动询问价格与档期（综合得分 85~100）。🟡 B级 (观望中·价值培育)：单向咨询师资、地址，痛点正在深挖阶段（综合得分 60~84）。⚪ C级 (低意向·泛咨询)：单轮冷淡提问、未暴露有效学情（综合得分 <60）。线索摘要卡片要素：孩子基础画像摘要（如 7岁·男）、提取到的痛点标签（如 [注意力弱] [大动作不协调]）、交谈轮次与活跃状态计数器。3.2 右侧：单线索深度研判舱（Lead Deep Dive）点击左侧任意线索卡片，右侧工作台无感切换并展示该家长的实时全维情报：A. 学情画像看板 (Slot Tracker Profile)展示由后端零温网关（TaskType.EXTRACTION）清洗并持久化的结构化实体：基础属性：年龄（7岁）、性别（男）、当前教育阶段（一年级）。核心痛点提炼：上课专注时长低于 10 分钟、动静转换控制弱、曾被班主任反馈小动作多。偏好画像：匹配意向教练（张晓峰）、偏好周六上午时段、中高预算敏感度。B. BANT 四维量化意向雷达 (BANT Radar Chart)基于 ECharts 构建的实时动态变形多边形雷达，家长每完成一轮交互，图形与得分秒级平滑过渡：B (Budget - 预算匹配度，0-100)：识别家长对费用的接受程度与消费力线索（如询问年课早鸟折后价，得分由 40 跳升至 85）。A (Authority - 决策权清晰度，0-100)：研判交谈者是否为直接决策人（如识别出“我是妈妈，主要由我决定”，得分定标 95）。N (Need - 痛点迫切度，0-100)：反映痛点解决的紧迫心理（如提及“刚上一年级坐不住，很担心落后”，得分提升至 98）。T (Timeline - 决策时效性，0-100)：考量到店到访周期（如点击“锁定本周末体验”，分值飙升至 90+）。综合转化指数 (Total Deal Score)：右上方大字号显式呈现加权分数（例：92 / 100）。C. 《30秒极速攻单建议》实时决策卡 (Instant Sales Playbook)当系统检测到家长点击方案卡或输入尾号锁定席位时，本模块以高亮警告色浮现，直接下发一线落地指引：家长心理底层透视：“家长当前核心焦虑在于‘幼小衔接适应不良，自控力差影响学习自信心’，存在轻微自责情绪；对名师资质极度关注，反感直接推销大课包。”现场破冰行动指南 (3步法)：Step 1（动作切入）：前台教务端一杯温水上前，避免切入价格，第一句开口话术：“妈妈您好，刚看您在看张晓峰教练的专注力教案，张教练刚好带完上一堂课，我带您和孩子看眼实训教室好吗？”Step 2（体验锚定）：引导孩子到旁边体验 30 秒“声光专注力反应灯”，由带班教练当场给出 1 句专业的体能自控力正面点评。Step 3（促单锁定）：向家长出示排班表：“您刚才在平板锁定的 9.9 元特惠排班张教练本周只有 3 个名额，周六上午 10 点正好有个空档，我直接为您划定工单好吗？”D. 对话实时同步流 (Live Transcript)镜像展示左端家长正在交谈的纯文本流，并在关键节点插入系统事件戳（如 [系统: 推送教练卡片#张晓峰]、[线索转化: 提交手机尾号 8821]）。四、 底层架构与大模型网关深度设计 (Architecture & LLM Gateway)系统架构严格贯彻“业务调度（LangGraph）与底层算力（Gateway）物理隔离”的工程铁律：Plaintext┌─────────────────────────────────────────────────────────────────────────────┐
│                         业务调度大脑 (LangGraph 状态机)                      │
│     - 意图识别节点 (Intent Router)       - 槽位提取节点 (Slot Extractor)   │
│     - 方案装配节点 (Plan Assembler)      - 策略建议生成 (Playbook Node)    │
│     - 确定性价格计算沙盒 (Deterministic Pricing Sandbox)                    │
└──────────────────────────────────────▲──────────────────────────────────────┘
                                       │ 统一请求
┌──────────────────────────────────────▼──────────────────────────────────────┐
│                           LLM Gateway (统一大模型网关)                      │
│  【统一收口】: 全工程唯一被允许 import 大模型 SDK 的核心模块               │
│  【路由策略】:                                                              │
│    ├─ TaskType.EXTRACTION:   Temperature=0.0 | Pydantic JSON 强制校验       │
│    └─ TaskType.CONSULTATION: Temperature=0.7 | 情感共情与对话生成          │
│  【防护屏障】: 统一配置指数退避重试 (max_retries=3)、熔断兜底、Token记账    │
└──────────────────────────────────────▲──────────────────────────────────────┘
                                       │ 标准协议封装
┌──────────────────────────────────────▼──────────────────────────────────────┐
│                            底层模型提供商 (Model Provider)                  │
│                     (Qwen-Plus / DeepSeek-Chat / 云端 API)                  │
└─────────────────────────────────────────────────────────────────────────────┘
4.1 网关三大铁律单一收口铁律：除 app/core/llm_gateway.py 外，任何业务代码（状态机、路由处理、工具链）严禁直接导入模型客户端类，杜绝逻辑碎片化。参数物理解耦：提取实体槽位（年龄、痛点、BANT 定级）强制走 TaskType.EXTRACTION（参数 temperature=0.0），配合 Pydantic 进行 Schema 校验；顾问沟通与攻单话术强制走 TaskType.CONSULTATION（参数 temperature=0.7），保证语气温暖且具备引导性。确定性防幻觉原则：课程报价、打折早鸟满减等数学逻辑交由 Python 本地沙盒函数执行，严禁由大模型心算，彻底杜绝商业报价客诉风险。五、 双端数据流转与协议规范 (Data Contract)双端通信完全由标准化 JSON 报文驱动，前后端通过 WebSocket 实时同频：5.1 数据流转时序拓扑Plaintext[家长端交互 (快捷气泡 / 文本)]
             │
             ▼ (HTTP POST / WebSocket)
   [FastAPI 后端接入层]
             │
             ▼
   [LangGraph 业务状态机]
      ├─ 1. 并发提取槽位 ──> [LLM Gateway (零温)] ──> Pydantic 校验并持久化
      ├─ 2. 推进业务阶段 ──> 计算 BANT 分值、匹配教练资料
      └─ 3. 生成引导话术 ──> [LLM Gateway (高温)] ──> 组装响应报文
             │
             ▼
   [WebSocket 统一广播信道]
      ├─────────────────────────────────────────┐
      ▼ (家长端报文)                             ▼ (机构端报文)
  1. 打印打字机文本回复                     1. 更新线索卡片与标签
  2. 原地渲染 CoachSolutionCard             2. 重绘 BANT 四维动态雷达
  3. 刷新底部 Prompt Chips 列表             3. 弹窗触发《30秒极速攻单建议》
5.2 核心传输报文 SchemaJSON{
  "event_type": "SESSION_UPDATE_EVENT",
  "session_id": "session_demo_1024",
  "timestamp": 1728000000,
  "parent_view": {
    "text_reply": "7岁正好是身体协调性和专注力成型的黄金期。针对这个阶段，为您匹配了国家一级体能训练师张教练：",
    "prompt_chips": [
      "张教练周末有课吗",
      "报一整年价格是多少",
      "离我们最近的校区在哪里"
    ],
    "ui_component": {
      "type": "coach_card",
      "data": {
        "coach_name": "张晓峰",
        "title": "国家一级体能训练师",
        "experience": "7年少儿教龄",
        "tags": [
          "引导型",
          "专注力纠偏",
          "趣味化训练"
        ],
        "solution_highlight": "20分钟节律动作感知 + 15分钟声光反应灯抗干扰训练",
        "trial_price": 9.9,
        "original_price": 298.0
      }
    }
  },
  "cockpit_view": {
    "lead_tier": "A",
    "total_score": 92,
    "student_profile": {
      "age": 7,
      "gender": "男",
      "grade": "一年级",
      "pain_points": [
        "专注力弱",
        "动静转换困难",
        "小动作多"
      ]
    },
    "bant": {
      "budget": 85,
      "authority": 95,
      "need": 98,
      "timeline": 90
    },
    "sales_playbook_30s": {
      "pain_point_root": "幼小衔接适应不良，自控力差影响学习自信心，对纯低价推销敏感。",
      "action_guide": "前台教务端温水上前，带孩子体验 30 秒声光专注力反应灯，顺势锁定义务试听名额。"
    }
  }
}
六、 前端工程实现与魔搭创空间部署规范6.1 前端工程技术栈框架：Vue 3 (Composition API, <script setup>) + Vite样式架构：Tailwind CSS（实现 iPad 拟物外观、响应式流式布局与呼吸发光特效）状态总线：Pinia（构建全局双端数据分发通道，管理各会话上下文）图表库：ECharts（配合 vue-echarts，完成 BANT 雷达图秒级形变渲染）通信协议：原生 WebSocket（具备自动重连与心跳保活逻辑）6.2 状态分发设计 (Pinia Store)JavaScriptimport { defineStore } from 'pinia';

export const useEduVisionStore = defineStore('eduVision', {
  state: () => ({
    sessionId: 'session_demo_001',
    messages: [],           // 对话流数据
    promptChips: [],        // 当前快捷气泡
    activeLead: {           // 机构端当前聚焦线索
      tier: 'C',
      score: 40,
      slots: {},
      bant: { budget: 40, authority: 50, need: 30, timeline: 30 },
      playbook: null
    },
    leadList: []            // 左侧线索队列
  }),
  actions: {
    handleIncomingPayload(payload) {
      // 1. 同步更新家长端消息与卡片
      if (payload.parent_view) {
        this.messages.push({
          role: 'assistant',
          text: payload.parent_view.text_reply,
          ui: payload.parent_view.ui_component
        });
        this.promptChips = payload.parent_view.prompt_chips || [];
      }
      // 2. 秒级更新机构端大盘指标
      if (payload.cockpit_view) {
        this.activeLead.tier = payload.cockpit_view.lead_tier;
        this.activeLead.score = payload.cockpit_view.total_score;
        this.activeLead.bant = payload.cockpit_view.bant;
        this.activeLead.slots = payload.cockpit_view.student_profile;
        this.activeLead.playbook = payload.cockpit_view.sales_playbook_30s;
      }
    }
  }
});
6.3 单体交付构建与静态托管为满足魔搭创空间（ModelScope Studio）单端口容器化交付要求，采用前端静态编译并由 FastAPI 一体化托管的模式：   Vite 打包重定向配置 (frontend/vite.config.js)：JavaScriptimport { defineConfig } from 'vite';
import vue from '@vitejs/plugin-vue';
import path from 'path';

export default defineConfig({
  plugins: [vue()],
  build: {
    outDir: path.resolve(__dirname, '../backend/app/static'),
    emptyOutDir: true
  }
});
FastAPI 静态挂载 (backend/app/main.py)：Pythonfrom fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

app = FastAPI()

# 业务接口与 WebSocket 路由注册
# app.include_router(...)

# 挂载前端打包静态产物
app.mount("/", StaticFiles(directory="app/static", html=True), name="static")
Docker 容器化规范 (backend/Dockerfile)：
魔搭创空间 Docker 模式要求监听固定端口 7860：   DockerfileFROM python:3.10-slim

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

EXPOSE 7860
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "7860"]