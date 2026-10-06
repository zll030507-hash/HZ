import { onBeforeUnmount, watchEffect } from 'vue'
import { createSocket } from './useSocket'
import { useConnStore } from '@/stores/conn'
import { useLeadStore } from '@/stores/leads'
import { useOverviewStore } from '@/stores/overview'

// 驾驶舱的实时连接：接收实时线索、看板累计数字、知识库未命中问题和房间人数
export function useCockpitSync(room) {
  const conn = useConnStore()
  const leads = useLeadStore()
  const overview = useOverviewStore()
  conn.room = room

  const socket = createSocket({
    role: 'cockpit',
    room,
    onMessage(msg) {
      if (msg.type === 'lead.update') leads.upsertLive(msg)
      else if (msg.type === 'lead.clear') leads.removeLive(msg.id)
      else if (msg.type === 'stats.update') overview.applyTotal(msg.total)
      else if (msg.type === 'misses.update') overview.applyMisses(msg.items)
      else if (msg.type === 'room.peers') conn.peers = { parent: msg.parent, cockpit: msg.cockpit }
    },
  })
  watchEffect(() => { conn.cockpit = socket.state.status })
  onBeforeUnmount(() => {
    socket.close()
    conn.cockpit = 'idle'
  })
  return socket
}
