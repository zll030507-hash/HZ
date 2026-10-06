<!-- 学情画像：孩子基本信息、痛点、关注点，以及信息收集进度（Slot Tracker） -->
<script setup>
import { computed } from 'vue'

const props = defineProps({
  lead: { type: Object, required: true },
  detail: { type: Object, required: true },
})

const SLOTS = [
  { key: 'age', label: '年龄' },
  { key: 'pain', label: '痛点' },
  { key: 'budget', label: '预算' },
  { key: 'authority', label: '决策人' },
  { key: 'timeline', label: '时间' },
]
const filled = computed(() => SLOTS.filter((s) => props.detail.slots[s.key]).length)
const childLine = computed(() => {
  const { age, gender, grade } = props.lead.child
  const ageText = typeof age === 'number' ? `${age} 岁` : age
  return [ageText, gender, grade].filter(Boolean).join(' · ') || '年龄待了解'
})
</script>

<template>
  <section class="glass-panel hud-corners flex min-w-0 flex-col gap-3 p-4">
    <h3 class="flex items-baseline justify-between text-sm font-semibold">
      学情画像<span class="font-mono text-[10px] font-normal uppercase tracking-[0.2em] text-deck-500">Profile</span>
    </h3>

    <p class="text-sm text-deck-100">{{ childLine }}</p>

    <dl class="space-y-2 text-xs">
      <div class="flex gap-2">
        <dt class="w-10 shrink-0 text-deck-500">痛点</dt>
        <dd class="flex flex-wrap gap-1.5">
          <span v-for="p in detail.profile.pains" :key="p" class="rounded-full bg-neon-orange/10 px-2 py-0.5 text-neon-orange">{{ p }}</span>
          <span v-if="!detail.profile.pains.length" class="text-deck-500">尚未了解</span>
        </dd>
      </div>
      <div class="flex gap-2">
        <dt class="w-10 shrink-0 text-deck-500">关注</dt>
        <dd class="flex flex-wrap gap-1.5">
          <span v-for="f in detail.profile.focus" :key="f" class="rounded-full bg-signal-400/10 px-2 py-0.5 text-signal-400">{{ f }}</span>
          <span v-if="!detail.profile.focus.length" class="text-deck-500">尚未了解</span>
        </dd>
      </div>
      <div class="flex gap-2">
        <dt class="w-10 shrink-0 text-deck-500">备注</dt>
        <dd class="text-deck-300">{{ detail.profile.note }}</dd>
      </div>
    </dl>

    <div class="mt-auto">
      <p class="mb-1.5 flex justify-between text-[11px] text-deck-300">
        信息收集进度<span class="font-mono">{{ filled }}/{{ SLOTS.length }}</span>
      </p>
      <div class="grid grid-cols-5 gap-1.5">
        <div v-for="s in SLOTS" :key="s.key" class="text-center">
          <div
            class="h-1.5 rounded-full transition-colors duration-500"
            :class="detail.slots[s.key] ? 'bg-signal-400 shadow-[0_0_8px_var(--color-signal-400)]' : 'bg-white/[0.08]'"
          />
          <span class="mt-1 block text-[10px]" :class="detail.slots[s.key] ? 'text-deck-100' : 'text-deck-500'">
            {{ detail.slots[s.key] ? '✓' : '✗' }} {{ s.label }}
          </span>
        </div>
      </div>
    </div>
  </section>
</template>
