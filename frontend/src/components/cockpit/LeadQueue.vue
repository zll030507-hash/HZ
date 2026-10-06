<!-- 区 2：实时线索队列。LIVE 正在接入（来自后端推送）+ 待跟进（预置的虚构线索，按意向分排序） -->
<script setup>
import { useLeadStore } from '@/stores/leads'
import LeadCard from './LeadCard.vue'

const store = useLeadStore()
</script>

<template>
  <div class="flex h-full min-h-0 flex-col p-4 text-deck-100">
    <header class="mb-3">
      <div class="flex items-baseline justify-between gap-2">
        <h2 class="text-sm font-semibold">实时线索队列</h2>
        <span class="font-mono text-[10px] uppercase tracking-[0.2em] text-deck-500">Live Leads</span>
      </div>
      <div class="mt-1.5 flex items-center justify-between gap-2">
        <p class="flex items-center gap-2 font-mono text-[10px] text-deck-500">
          最近 {{ store.leads.length }} 条
          <span class="text-signal-400">A {{ store.countByGrade.A ?? 0 }}</span>
          <span class="text-neon-blue">B {{ store.countByGrade.B ?? 0 }}</span>
          <span class="text-deck-300">C {{ store.countByGrade.C ?? 0 }}</span>
        </p>
        <button
          class="flex items-center gap-1.5 rounded-full border px-2 py-0.5 text-[10px] transition"
          :class="store.follow ? 'border-signal-400/50 text-signal-400' : 'border-deck-700 text-deck-500 hover:text-deck-300'"
          title="开启后，家长端一有动作，主控舱就自动切到这条实时线索"
          @click="store.toggleFollow()"
        >
          <span class="relative h-2.5 w-4 rounded-full transition" :class="store.follow ? 'bg-signal-400/40' : 'bg-deck-700'">
            <span class="absolute top-0.5 h-1.5 w-1.5 rounded-full transition-all" :class="store.follow ? 'left-2 bg-signal-400' : 'left-0.5 bg-deck-500'" />
          </span>
          跟随实时线索
        </button>
      </div>
    </header>

    <div class="min-h-0 flex-1 space-y-4 overflow-y-auto pr-1">
      <section>
        <h3 class="mb-2 flex items-center gap-1.5 font-mono text-[11px] font-medium tracking-wider text-signal-400">
          <span class="h-1.5 w-1.5 rounded-full bg-signal-400 shadow-[0_0_8px_var(--color-signal-400)] animate-breathe" />LIVE 正在接入
        </h3>
        <TransitionGroup tag="div" name="live" class="space-y-2">
          <LeadCard
            v-for="l in store.live" :key="l.id" :lead="l" live
            :selected="store.selectedId === l.id" @select="store.select"
          />
        </TransitionGroup>
        <!-- 等待接入：不显示"暂无数据"，而是提示评委从左侧开始 -->
        <div v-if="!store.live.length" class="glass-panel hud-corners space-y-2.5 p-3">
          <p class="flex items-center gap-2 text-xs text-deck-300">
            <span class="flex gap-0.5">
              <span v-for="i in 3" :key="i" class="h-1 w-1 rounded-full bg-signal-400 animate-typing" :style="{ animationDelay: `${i * 0.15}s` }" />
            </span>
            等待家长接入
          </p>
          <p class="text-[11px] text-deck-500">在 iPad 上开始对话，这里会实时出现新线索</p>
          <div class="shimmer h-1 w-full rounded" />
        </div>
      </section>

      <section>
        <h3 class="mb-2 font-mono text-[11px] font-medium tracking-wider text-deck-300">待跟进 · 按意向分排序</h3>
        <div class="space-y-2">
          <LeadCard
            v-for="l in store.followUps" :key="l.id" :lead="l"
            :selected="store.selectedId === l.id" @select="store.select"
          />
        </div>
      </section>
    </div>
  </div>
</template>

<style scoped>
.live-enter-active { transition: opacity 0.5s ease, transform 0.5s cubic-bezier(0.2, 0.8, 0.2, 1); }
.live-leave-active { transition: opacity 0.3s ease, transform 0.3s ease; }
.live-enter-from { opacity: 0; transform: translateY(-16px) scale(0.97); }
.live-leave-to { opacity: 0; transform: translateX(24px); }
</style>
