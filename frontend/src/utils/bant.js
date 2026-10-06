// BANT 综合分与定级：由代码计算，不手写、不交给模型。权重暂按平均，接入模型后再调整（见 HZ.md 待办事项）
export const BANT_AXES = [
  { key: 'budget', label: '预算', en: 'Budget' },
  { key: 'authority', label: '决策权', en: 'Authority' },
  { key: 'need', label: '需求', en: 'Need' },
  { key: 'timeline', label: '时间', en: 'Timeline' },
]

export const scoreOf = (bant) => Math.round(BANT_AXES.reduce((sum, a) => sum + bant[a.key], 0) / BANT_AXES.length)

export const gradeOf = (score) => (score >= 80 ? 'A' : score >= 60 ? 'B' : 'C')
