<!-- /cockpit：机构端单独全屏 = 线索队列 + 主控舱。双设备演示时先打开这里，再在 iPad 上打开顶部显示的家长端链接。
     顶部切换到"知识库管理"时，线索队列和主控舱换成管理后台（实时连接不断开） -->
<script setup>
import { computed } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import LeadQueue from '@/components/cockpit/LeadQueue.vue'
import CommandDeck from '@/components/cockpit/CommandDeck.vue'
import AdminConsole from '@/components/admin/AdminConsole.vue'
import PanelToggle from '@/components/admin/PanelToggle.vue'
import { useCockpitSync } from '@/composables/useCockpitSync'
import { resolveRoom } from '@/realtime/room'
import { useConnStore } from '@/stores/conn'
import { useAdminStore } from '@/stores/admin'

const route = useRoute()
const room = resolveRoom(route.query)
if (route.query.room !== room) useRouter().replace({ query: { ...route.query, room } })   // 房间号写进地址，刷新后不变
useCockpitSync(room)
const conn = useConnStore()
const admin = useAdminStore()

const kioskUrl = computed(() => `${location.origin}/kiosk?room=${room}`)
</script>

<template>
  <div class="stage-bg relative flex h-screen flex-col overflow-hidden">
    <header class="flex shrink-0 flex-wrap items-center gap-x-4 gap-y-1 border-b border-deck-700/60 bg-deck-900/60 px-5 py-2 text-xs text-deck-300 backdrop-blur-md">
      <span class="font-mono">房间 <span class="text-sm font-semibold tracking-widest text-signal-400">{{ room }}</span></span>
      <span class="truncate">家长端链接：<span class="font-mono text-deck-100 select-all">{{ kioskUrl }}</span></span>
      <PanelToggle class="ml-auto" />
      <span class="flex items-center gap-1.5">
        <span class="h-2 w-2 rounded-full" :class="conn.peers.parent ? 'bg-signal-400 shadow-[0_0_8px_var(--color-signal-400)]' : 'bg-deck-500'" />
        家长端{{ conn.peers.parent ? '已连接' : '未连接' }}
      </span>
      <span class="flex items-center gap-1.5">
        <span class="h-2 w-2 rounded-full" :class="conn.cockpit === 'open' ? 'bg-signal-400' : 'bg-alert-400 animate-pulse'" />
        驾驶舱{{ conn.cockpit === 'open' ? '实时流已连接' : '连接中…' }}
      </span>
    </header>
    <div v-if="!admin.open" class="grid min-h-0 flex-1 grid-cols-1 overflow-y-auto lg:grid-cols-[20fr_47fr] lg:overflow-hidden">
      <div class="relative min-h-[60vh] lg:min-h-0">
        <LeadQueue />
        <span class="glow-divider hidden lg:block" />
      </div>
      <CommandDeck class="min-h-[80vh] lg:min-h-0" />
    </div>
    <AdminConsole v-else closable class="min-h-0 flex-1" @close="admin.closePanel()" />
    <div class="scanlines fixed inset-0 z-50" />
  </div>
</template>
