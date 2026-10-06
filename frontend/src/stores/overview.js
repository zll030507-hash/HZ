import { defineStore } from 'pinia'
import base from '@demo/overview.json'

const round1 = (v) => Math.round(v * 10) / 10
const MISSES_SHOWN = 6

// 全盘看板 = 演示基数（data/demo/overview.json）+ 本房间实时累计（stats.update 的 total）
// 知识库未命中预警 = 后端盲区问题表的真实问题（misses.update，标"实时"，排在前面）+ 演示基数
export const useOverviewStore = defineStore('overview', {
  state: () => ({ total: {}, liveMisses: [] }),
  getters: {
    funnel: (s) => base.funnel.map((f) => ({ ...f, value: f.value + (s.total[f.key] ?? 0) })),
    kpis() {
      const v = Object.fromEntries(this.funnel.map((f) => [f.key, f.value]))
      const live = {
        visits: v.visits,
        phoneRate: round1((v.phones / v.visits) * 100),
        adoption: round1((v.bookings / v.plans) * 100),
      }
      return base.kpis.map((k) => (k.key in live ? { ...k, value: live[k.key] } : k))
    },
    focus: () => base.focus,
    misses: (s) => {
      const live = s.liveMisses.map((m) => ({ ...m, live: true }))
      const seen = new Set(live.map((m) => m.q))
      return [...live, ...base.misses.filter((m) => !seen.has(m.q))].slice(0, MISSES_SHOWN)
    },
  },
  actions: {
    applyTotal(total) {
      this.total = { ...total }
    },
    applyMisses(items) {
      this.liveMisses = Array.isArray(items) ? items : []
    },
  },
})
