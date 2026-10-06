import { defineStore } from 'pinia'

// 连接状态：供顶部状态胶囊和驾驶舱的配对提示使用
export const useConnStore = defineStore('conn', {
  state: () => ({
    room: null,
    parent: 'idle',        // idle | connecting | open | reconnecting | rejected
    cockpit: 'idle',
    offline: false,        // 家长端是否正在使用本地剧本兜底
    peers: { parent: 0, cockpit: 0 },
  }),
  getters: {
    // 分屏页的综合状态：live 实时联动 / connecting 连接中 / offline 离线演示
    harness(s) {
      if (s.parent === 'open' && s.cockpit === 'open' && !s.offline) return 'live'
      if (s.offline || s.parent === 'rejected' || s.cockpit === 'rejected') return 'offline'
      return 'connecting'
    },
  },
})
