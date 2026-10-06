import { defineStore } from 'pinia'
import demo from '@demo/leads.json'
import demoDetails from '@demo/lead-details.json'
import { gradeOf, scoreOf } from '@/utils/bant'

// 综合分和等级由代码根据 BANT 四项计算，数据文件里不写
const withScore = (lead) => {
  const score = scoreOf(lead.bant)
  return { ...lead, score, grade: gradeOf(score) }
}

// 线索：预置的虚构线索来自 data/demo；实时线索由后端 lead.update 推送（分数已由后端按同样规则算好）
export const useLeadStore = defineStore('leads', {
  state: () => ({
    leads: demo.leads.map(withScore),
    details: { ...demoDetails.details },
    selectedId: null,          // 选中后主控舱切换到单客攻单视图
    follow: true,              // 跟随实时线索：有实时更新时自动切到它的攻单视图
  }),
  getters: {
    live: (s) => s.leads.filter((l) => l.status === 'live'),
    followUps: (s) => s.leads.filter((l) => l.status !== 'live').sort((a, b) => b.score - a.score),
    countByGrade: (s) => s.leads.reduce((acc, l) => ({ ...acc, [l.grade]: (acc[l.grade] ?? 0) + 1 }), {}),
    selected: (s) => s.leads.find((l) => l.id === s.selectedId) ?? null,
    selectedDetail: (s) => s.details[s.selectedId] ?? null,
  },
  actions: {
    // 手动操作：点了别的线索或返回看板，就不再自动跟随
    select(id) {
      const isLive = this.live.some((l) => l.id === id)
      this.selectedId = this.selectedId === id ? null : id
      this.follow = isLive && this.selectedId === id
    },
    clear() {
      this.selectedId = null
      this.follow = false
    },
    toggleFollow() {
      this.follow = !this.follow
      if (this.follow && this.live.length) this.selectedId = this.live[0].id
    },

    upsertLive({ lead, detail }) {
      const i = this.leads.findIndex((l) => l.id === lead.id)
      if (i === -1) this.leads.unshift(lead)
      else this.leads[i] = lead
      this.details[lead.id] = detail
      if (this.follow) this.selectedId = lead.id
    },
    removeLive(id) {
      this.leads = this.leads.filter((l) => l.id !== id)
      delete this.details[id]
      if (this.selectedId === id) this.selectedId = null
    },
  },
})
