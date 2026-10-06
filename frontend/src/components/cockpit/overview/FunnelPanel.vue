<!-- 转化漏斗：逐级变窄、居中的发光条，依次长出；右侧显示相对上一级的转化率 -->
<script setup>
import { computed, onMounted, ref } from 'vue'

const props = defineProps({ data: { type: Array, required: true } })

const max = computed(() => props.data[0].value)
const shown = ref(false)
onMounted(() => requestAnimationFrame(() => { shown.value = true }))

const rate = (i) => (i === 0 ? '' : `${Math.round((props.data[i].value / props.data[i - 1].value) * 100)}%`)
</script>

<template>
  <ol class="flex h-full flex-col justify-around gap-2">
    <li v-for="(s, i) in data" :key="s.name" class="grid grid-cols-[4.5em_1fr_3.5em] items-center gap-3">
      <span class="text-xs text-deck-300">{{ s.name }}</span>
      <div class="relative flex h-6 justify-center">
        <div
          class="flex h-full items-center justify-center rounded-md bg-gradient-to-r from-signal-400/80 via-neon-blue/80 to-neon-violet/80
                 shadow-[0_0_14px_rgb(79_124_255/0.45)] transition-[width] duration-700 ease-out"
          :style="{ width: shown ? `${(s.value / max) * 100}%` : '0%', transitionDelay: `${i * 120}ms` }"
        >
          <span class="font-mono text-[11px] font-semibold text-deck-950">{{ s.value }}</span>
        </div>
      </div>
      <span class="text-right font-mono text-[11px] text-deck-300">{{ rate(i) }}</span>
    </li>
  </ol>
</template>
