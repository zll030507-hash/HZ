<!-- 知识库未命中预警：AI 无法依据现有资料回答、需要补充的问题。橙色与家长端呼应，表示信号来自家长 -->
<script setup>
import { useAdminStore } from '@/stores/admin'

defineProps({ data: { type: Array, required: true } })
const admin = useAdminStore()
</script>

<template>
  <section class="glass-panel !border-neon-orange/35 p-3.5 shadow-[0_0_20px_-6px_rgb(255_138_61/0.35)]">
    <header class="mb-2.5 flex items-center gap-2">
      <svg viewBox="0 0 24 24" class="h-4 w-4 shrink-0 text-neon-orange drop-shadow-[0_0_4px_rgb(255_138_61/0.8)]" fill="none" stroke="currentColor" stroke-width="2" aria-hidden="true">
        <path d="M12 3 2 20h20L12 3Z" stroke-linejoin="round" /><path d="M12 10v4M12 17h.01" stroke-linecap="round" />
      </svg>
      <h3 class="text-sm font-semibold text-neon-orange">知识库未命中预警</h3>
      <span class="truncate text-[11px] text-deck-500">AI 答不上来、需要补充资料的问题</span>
    </header>
    <ul class="grid grid-cols-1 gap-2 xl:grid-cols-2">
      <li v-for="m in data" :key="m.q" class="flex items-center justify-between gap-3 rounded-lg bg-neon-orange/[0.06] px-3 py-1.5">
        <span class="flex min-w-0 items-center gap-1.5">
          <span v-if="m.live" class="shrink-0 rounded bg-neon-orange/20 px-1 text-[10px] text-neon-orange">实时</span>
          <span class="truncate text-xs text-deck-100">{{ m.q }}</span>
        </span>
        <span class="flex shrink-0 items-center gap-2">
          <span class="font-mono text-[11px] text-alert-400">{{ m.count }} 次</span>
          <!-- 实时问题可以直接去补录（演示数据只是示意） -->
          <button v-if="m.live" class="rounded border border-neon-orange/40 px-1.5 text-[10px] text-neon-orange hover:bg-neon-orange/10" @click="admin.openPanel(m.q)">去补录</button>
        </span>
      </li>
    </ul>
  </section>
</template>
