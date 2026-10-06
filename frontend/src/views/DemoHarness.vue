<!-- 评委分屏演示页：区 1 家长端 33% / 区 2 线索队列 20% / 区 3 主控舱 47%，锁定一屏，深色舞台。
     顶部切换到"知识库管理"时，右侧（区 2 + 区 3）换成管理后台，左侧 iPad 不动、驾驶舱实时连接不断开。
     左右两端各自建立 WebSocket 连接（与双设备演示完全一致），共用本页自动生成的房间 -->
<script setup>
import { computed } from 'vue'
import { useRoute } from 'vue-router'
import IpadFrame from '@/components/parent/IpadFrame.vue'
import ParentPortal from './ParentPortal.vue'
import LeadQueue from '@/components/cockpit/LeadQueue.vue'
import CommandDeck from '@/components/cockpit/CommandDeck.vue'
import AdminConsole from '@/components/admin/AdminConsole.vue'
import PanelToggle from '@/components/admin/PanelToggle.vue'
import { useCockpitSync } from '@/composables/useCockpitSync'
import { resolveRoom } from '@/realtime/room'
import { useConnStore } from '@/stores/conn'
import { useAdminStore } from '@/stores/admin'

const room = resolveRoom(useRoute().query)
useCockpitSync(room)
const conn = useConnStore()
const admin = useAdminStore()

const STATUS = {
  live: { text: '实时流已连接', dot: 'bg-signal-400 shadow-[0_0_8px_var(--color-signal-400)] animate-breathe', box: 'border-signal-400/40 text-signal-400' },
  connecting: { text: '连接中…', dot: 'bg-alert-400 animate-pulse', box: 'border-alert-400/40 text-alert-400' },
  offline: { text: '离线演示', dot: 'bg-deck-500', box: 'border-deck-700 text-deck-300' },
}
const status = computed(() => STATUS[conn.harness])
</script>

<template>
  <div class="stage-bg relative flex h-screen flex-col overflow-hidden text-deck-100">
    <header class="relative flex h-12 shrink-0 items-center justify-between gap-4 bg-deck-900/60 px-5 backdrop-blur-md">
      <div class="flex min-w-0 items-baseline gap-3">
        <h1 class="neon-text truncate text-sm font-semibold">EduVision AI 评委全景演示工作台</h1>
        <span class="hidden font-mono text-[10px] uppercase tracking-[0.2em] text-deck-500 md:inline">Dual-Screen Simulator</span>
      </div>
      <div class="flex shrink-0 items-center gap-2 text-xs">
        <PanelToggle />
        <span
          class="flex items-center gap-1.5 rounded-full border bg-deck-900/70 px-2.5 py-1" :class="status.box"
          :title="`房间 ${room} · 家长端 ${conn.parent} · 驾驶舱 ${conn.cockpit}`"
        >
          <span class="h-2 w-2 rounded-full" :class="status.dot" />{{ status.text }}
        </span>
        <span class="hidden rounded-full border border-neon-orange/30 bg-neon-orange/10 px-2.5 py-1 text-neon-orange/90 sm:inline">
          环境：演示沙盒
        </span>
      </div>
      <!-- 顶部栏底边的霓虹细线 -->
      <span class="absolute inset-x-0 bottom-0 h-px bg-gradient-to-r from-transparent via-neon-blue/50 to-transparent" />
    </header>

    <!-- 1024px 以下改为上下排列并允许滚动，作为兜底 -->
    <main class="grid min-h-0 flex-1 grid-cols-1 overflow-y-auto lg:grid-cols-[33fr_20fr_47fr] lg:overflow-hidden">
      <section class="relative min-h-[80vh] p-6 lg:min-h-0">
        <IpadFrame>
          <ParentPortal />
        </IpadFrame>
        <span class="glow-divider hidden lg:block" />
      </section>
      <template v-if="!admin.open">
        <div class="relative min-h-[60vh] lg:min-h-0">
          <LeadQueue />
          <span class="glow-divider hidden lg:block" />
        </div>
        <CommandDeck class="min-h-[80vh] lg:min-h-0" />
      </template>
      <AdminConsole v-else closable class="min-h-[80vh] lg:col-span-2 lg:min-h-0" @close="admin.closePanel()" />
    </main>

    <div class="scanlines fixed inset-0 z-50" />
  </div>
</template>
