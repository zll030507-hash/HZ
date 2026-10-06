<!-- BANT 意向雷达：进入时从中心展开；切换线索时平滑变形。下方为购买力评级与综合分 -->
<script setup>
import { computed } from 'vue'
import LazyChart from '@/components/charts/LazyChart.vue'
import { BANT_AXES } from '@/utils/bant'

const props = defineProps({ lead: { type: Object, required: true } })

const GRADE_STYLE = {
  A: 'border-signal-400/60 bg-signal-400/10 text-signal-400 shadow-[0_0_12px_rgb(45_212_230/0.4)]',
  B: 'border-neon-blue/60 bg-neon-blue/10 text-neon-blue',
  C: 'border-deck-500/60 bg-deck-500/10 text-deck-300',
}

const option = computed(() => ({
  radar: {
    indicator: BANT_AXES.map((a) => ({ name: `${a.label}\n${a.en}`, max: 100 })),
    radius: '58%',
    center: ['50%', '54%'],
    splitNumber: 4,
    axisName: { color: '#9fb0cf', fontSize: 11, lineHeight: 14 },
    splitLine: { lineStyle: { color: 'rgba(148,180,255,0.12)' } },
    splitArea: { areaStyle: { color: ['rgba(79,124,255,0.02)', 'rgba(79,124,255,0.05)'] } },
    axisLine: { lineStyle: { color: 'rgba(148,180,255,0.15)' } },
  },
  tooltip: {
    backgroundColor: 'rgba(11,19,36,0.92)',
    borderColor: 'rgba(148,180,255,0.2)',
    textStyle: { color: '#e6ecf5' },
  },
  series: [{
    type: 'radar',
    name: 'BANT',
    data: [{ value: BANT_AXES.map((a) => props.lead.bant[a.key]), name: props.lead.title }],
    symbol: 'circle',
    symbolSize: 6,
    itemStyle: { color: '#2dd4e6', shadowBlur: 8, shadowColor: '#2dd4e6' },
    lineStyle: { color: '#2dd4e6', width: 2, shadowBlur: 12, shadowColor: 'rgba(45,212,230,0.8)' },
    areaStyle: {
      color: {                                    // 纯配置写法的渐变，不需要引入 ECharts
        type: 'radial', x: 0.5, y: 0.5, r: 0.7,
        colorStops: [
          { offset: 0, color: 'rgba(139,124,246,0.15)' },
          { offset: 1, color: 'rgba(45,212,230,0.45)' },
        ],
      },
    },
    label: { show: true, color: '#e6ecf5', fontSize: 10, fontFamily: 'ui-monospace, Consolas, monospace' },
    animationDuration: 900,
    animationDurationUpdate: 800,
    animationEasingUpdate: 'cubicInOut',
  }],
}))
</script>

<template>
  <section class="glass-panel hud-corners flex min-w-0 flex-col p-4">
    <h3 class="flex items-baseline justify-between text-sm font-semibold">
      BANT 意向雷达<span class="font-mono text-[10px] font-normal uppercase tracking-[0.2em] text-deck-500">Intent Radar</span>
    </h3>
    <!-- 图表组件自带 height: 100%，用固定高度的容器包住，避免撑满卡片挤掉下方评级 -->
    <div class="h-56 shrink-0">
      <LazyChart :option="option" />
    </div>
    <div class="flex items-center justify-between gap-2 border-t border-white/[0.06] pt-2.5">
      <span class="flex items-center gap-2 text-xs text-deck-300">
        购买力评级
        <span class="flex h-6 w-6 items-center justify-center rounded-md border font-mono text-xs font-bold" :class="GRADE_STYLE[lead.grade]">
          {{ lead.grade }}
        </span>
      </span>
      <span class="text-xs text-deck-300">
        综合 <span class="font-mono text-lg font-semibold text-deck-100 [text-shadow:0_0_12px_rgb(45_212_230/0.6)]">{{ lead.score }}</span> 分
      </span>
    </div>
    <p class="mt-1 text-right text-[10px] text-deck-500">四项平均，权重待接入模型后调整</p>
  </section>
</template>
