import { defineStore } from 'pinia'
import snapshot from '@demo/catalog.json'

// 家长端卡片数据（品牌、方案卡、体验课、价格明细、时间偏好）：后端 GET /api/catalog 从数据库读取、价格由后端计算；
// 后端不可用时使用打包的快照 data/demo/catalog.json（由 scripts/build_catalog.py 生成，与接口内容一致），离线演示不受影响
export const useCatalogStore = defineStore('catalog', {
  state: () => ({ ...snapshot, source: 'snapshot' }),
  actions: {
    async load() {
      try {
        const res = await fetch('/api/catalog')
        if (!res.ok) return
        this.$patch({ ...(await res.json()), source: 'api' })
      } catch {
        // 后端不可用：保留快照
      }
    },
  },
})
