import { createRouter, createWebHistory } from 'vue-router'
import DemoHarness from '@/views/DemoHarness.vue'
import ParentPortal from '@/views/ParentPortal.vue'
import CockpitDashboard from '@/views/CockpitDashboard.vue'
import AdminPage from '@/views/AdminPage.vue'

// History 模式：线上刷新 /kiosk 等地址时，需要 FastAPI 兜底返回 index.html（F4 实现）
export default createRouter({
  history: createWebHistory(),
  routes: [
    { path: '/', component: DemoHarness },              // 评委分屏演示页
    { path: '/kiosk', component: ParentPortal },        // 家长端单独全屏
    { path: '/cockpit', component: CockpitDashboard },  // 驾驶舱单独全屏
    { path: '/admin', component: AdminPage },           // 知识库管理后台单独全屏（需要管理密钥）
    { path: '/:pathMatch(.*)*', redirect: '/' },
  ],
})
