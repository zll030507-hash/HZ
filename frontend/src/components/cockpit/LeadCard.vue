<!-- 单条线索卡片：等级徽标、标题、摘要、标签、意向分进度条；live 时显示"正在对话"并带呼吸光 -->
<script setup>
import { computed } from 'vue'

const props = defineProps({
  lead: { type: Object, required: true },
  selected: { type: Boolean, default: false },
  live: { type: Boolean, default: false },
})
defineEmits(['select'])

const GRADE = {
  A: { badge: 'border-signal-400/60 bg-signal-400/10 text-signal-400 shadow-[0_0_10px_rgb(45_212_230/0.35)]', bar: 'from-signal-400 to-neon-blue' },
  B: { badge: 'border-neon-blue/60 bg-neon-blue/10 text-neon-blue', bar: 'from-neon-blue to-neon-violet' },
  C: { badge: 'border-deck-500/60 bg-deck-500/10 text-deck-300', bar: 'from-deck-500 to-deck-300' },
}
const g = computed(() => GRADE[props.lead.grade] ?? GRADE.C)
</script>

<template>
  <button
    type="button"
    class="glass-panel group w-full p-3 text-left transition duration-200 hover:border-signal-400/40"
    :class="[
      live && 'hud-corners animate-live-glow',
      selected && '!border-signal-400/70 shadow-[0_0_18px_rgb(45_212_230/0.25)]',
    ]"
    @click="$emit('select', lead.id)"
  >
    <div class="flex items-start gap-2.5">
      <span class="mt-0.5 flex h-6 w-6 shrink-0 items-center justify-center rounded-md border font-mono text-xs font-bold" :class="g.badge">
        {{ lead.grade }}
      </span>
      <div class="min-w-0 flex-1">
        <div class="flex items-baseline justify-between gap-2">
          <p class="truncate text-[13px] font-semibold text-deck-100">{{ lead.title }}</p>
          <span class="shrink-0 font-mono text-[10px] text-deck-500">{{ lead.lastActive }}</span>
        </div>
        <p class="mt-1 line-clamp-2 text-[11px] leading-relaxed text-deck-300">{{ lead.summary }}</p>
      </div>
    </div>

    <div class="mt-2.5 flex flex-wrap items-center gap-1.5">
      <span v-if="live" class="flex items-center gap-1 rounded-full bg-signal-400/10 px-2 py-0.5 text-[10px] text-signal-400">
        正在对话
        <span class="flex gap-0.5">
          <span v-for="i in 3" :key="i" class="h-1 w-1 rounded-full bg-signal-400 animate-typing" :style="{ animationDelay: `${i * 0.15}s` }" />
        </span>
      </span>
      <span v-if="lead.phoneLeft" class="rounded-full bg-emerald-400/10 px-2 py-0.5 text-[10px] text-emerald-300">已留电</span>
      <span class="rounded-full bg-neon-violet/10 px-2 py-0.5 text-[10px] text-neon-violet">{{ lead.stage }}</span>
      <span v-for="t in lead.tags" :key="t" class="rounded-full bg-white/[0.05] px-2 py-0.5 text-[10px] text-deck-300">{{ t }}</span>
    </div>

    <div class="mt-2.5 flex items-center gap-2">
      <div class="h-1 flex-1 overflow-hidden rounded-full bg-white/[0.06]">
        <div class="h-full rounded-full bg-gradient-to-r transition-[width] duration-700" :class="g.bar" :style="{ width: `${lead.score}%` }" />
      </div>
      <span class="font-mono text-[10px] text-deck-300">{{ lead.score }}</span>
    </div>
  </button>
</template>
