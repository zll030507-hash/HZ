<!-- 演示页 / 驾驶舱顶部的切换：右侧显示"驾驶舱"还是"知识库管理"。数字是驾驶舱收到的实时盲区数（不需要密钥） -->
<script setup>
import { useAdminStore } from '@/stores/admin'
import { useOverviewStore } from '@/stores/overview'

const admin = useAdminStore()
const overview = useOverviewStore()
</script>

<template>
  <div class="flex items-center rounded-full border border-deck-700 bg-deck-900/70 p-0.5 text-xs">
    <button class="rounded-full px-2.5 py-0.5 transition" :class="!admin.open ? 'bg-signal-400/15 text-signal-400' : 'text-deck-500 hover:text-deck-300'"
            @click="admin.closePanel()">驾驶舱</button>
    <button class="flex items-center gap-1 rounded-full px-2.5 py-0.5 transition" :class="admin.open ? 'bg-signal-400/15 text-signal-400' : 'text-deck-500 hover:text-deck-300'"
            @click="admin.openPanel()">
      知识库管理
      <span v-if="overview.liveMisses.length" class="rounded-full bg-neon-orange/20 px-1.5 font-mono text-[10px] text-neon-orange">{{ overview.liveMisses.length }}</span>
    </button>
  </div>
</template>
