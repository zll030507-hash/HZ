<!-- 核心指标卡：数字滚动出现 + 较昨日变化 + 7 日趋势线。变化是否"向好"由 goodWhenDown 决定颜色；
     实时数据变化时数字平滑过渡，卡片短暂高亮 -->
<script setup>
import { computed, ref, watch } from 'vue'
import { useCountUp } from '@/composables/useCountUp'
import Sparkline from './Sparkline.vue'

const props = defineProps({ kpi: { type: Object, required: true } })

const display = useCountUp(() => props.kpi.value, { decimals: props.kpi.decimals })
const flash = ref(false)
watch(() => props.kpi.value, () => {
  flash.value = false
  requestAnimationFrame(() => { flash.value = true })
  setTimeout(() => { flash.value = false }, 1600)
})
const good = computed(() => (props.kpi.delta < 0) === props.kpi.goodWhenDown)
const deltaText = computed(() => {
  const d = props.kpi.delta
  return `${d > 0 ? '↑' : '↓'} ${Math.abs(d)}${props.kpi.deltaUnit === 'pt' ? ' 个百分点' : '%'}`
})
</script>

<template>
  <div
    class="glass-panel hud-corners flex min-w-0 flex-col p-4 transition-shadow duration-500" :title="kpi.hint"
    :class="flash && '!border-signal-400/70 shadow-[0_0_24px_rgb(45_212_230/0.45)]'"
  >
    <p class="truncate text-xs text-deck-300">{{ kpi.label }}</p>
    <p class="mt-1.5 font-mono text-[28px] font-semibold leading-none tracking-tight text-deck-100 [text-shadow:0_0_14px_rgb(79_124_255/0.55)]">
      {{ display }}<span class="ml-0.5 text-base text-deck-300">{{ kpi.unit }}</span>
    </p>
    <div class="mt-2 flex items-center gap-2">
      <span class="shrink-0 whitespace-nowrap font-mono text-[10px]" :class="good ? 'text-signal-400' : 'text-neon-orange'">
        {{ deltaText }}
      </span>
      <span class="truncate text-[10px] text-deck-500">较昨日</span>
    </div>
    <Sparkline class="mt-2" :data="kpi.trend" :tone="good ? 'good' : 'bad'" />
  </div>
</template>
