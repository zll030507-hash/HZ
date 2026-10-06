// 金额显示。价格一律由后端代码计算（backend/app/services/catalog.py，以分为单位），前端只负责格式化，不做计算。
export const formatYuan = (fen) => `¥${(fen / 100).toLocaleString('zh-CN', { maximumFractionDigits: 2 })}`

export const yuan = (value) => formatYuan(Math.round(value * 100))
