<!-- 7 日趋势小折线：加载时从左向右"画"出来；tone 为 good 用青色，bad 用橙色 -->
<script setup>
import { computed, useId } from 'vue'

const props = defineProps({
  data: { type: Array, required: true },
  tone: { type: String, default: 'good' },
})

const W = 100
const H = 28
const id = useId()
const color = computed(() => (props.tone === 'good' ? 'var(--color-signal-400)' : 'var(--color-neon-orange)'))

const points = computed(() => {
  const min = Math.min(...props.data)
  const span = Math.max(...props.data) - min || 1
  return props.data.map((v, i) => [
    (i / (props.data.length - 1)) * W,
    H - 3 - ((v - min) / span) * (H - 6),
  ])
})
const line = computed(() => points.value.map(([x, y], i) => `${i ? 'L' : 'M'}${x.toFixed(1)},${y.toFixed(1)}`).join(' '))
const area = computed(() => `${line.value} L${W},${H} L0,${H} Z`)
</script>

<template>
  <svg :viewBox="`0 0 ${W} ${H}`" preserveAspectRatio="none" class="h-7 w-full overflow-visible">
    <defs>
      <linearGradient :id="`${id}-fill`" x1="0" y1="0" x2="0" y2="1">
        <stop offset="0%" :stop-color="color" stop-opacity="0.28" />
        <stop offset="100%" :stop-color="color" stop-opacity="0" />
      </linearGradient>
    </defs>
    <path :d="area" :fill="`url(#${id}-fill)`" class="spark-area" />
    <path
      :d="line" fill="none" :stroke="color" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"
      vector-effect="non-scaling-stroke" pathLength="1" class="spark-line" :style="{ filter: `drop-shadow(0 0 3px ${color})` }"
    />
  </svg>
</template>

<style scoped>
.spark-line { stroke-dasharray: 1; stroke-dashoffset: 1; animation: draw 1.4s ease-out 0.2s forwards; }
.spark-area { opacity: 0; animation: fade 0.8s ease-out 1s forwards; }
@keyframes draw { to { stroke-dashoffset: 0; } }
@keyframes fade { to { opacity: 1; } }
@media (prefers-reduced-motion: reduce) {
  .spark-line { stroke-dashoffset: 0; }
  .spark-area { opacity: 1; }
}
</style>
