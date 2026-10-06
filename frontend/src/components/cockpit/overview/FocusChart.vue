<!-- 家长关注焦点分布：ECharts 横向条形图，青→蓝→紫渐变带光晕，加载时从左向右长出 -->
<script setup>
import { computed } from 'vue'
import LazyChart from '@/components/charts/LazyChart.vue'

const props = defineProps({ data: { type: Array, required: true } })

const option = computed(() => ({
  grid: { left: 4, right: 44, top: 6, bottom: 6, containLabel: true },
  xAxis: { type: 'value', max: Math.max(...props.data.map((d) => d.value)) * 1.15, show: false },
  yAxis: {
    type: 'category',
    inverse: true,
    data: props.data.map((d) => d.name),
    axisLine: { show: false },
    axisTick: { show: false },
    axisLabel: { color: '#9fb0cf', fontSize: 12, margin: 12 },
  },
  tooltip: {
    trigger: 'item',
    backgroundColor: 'rgba(11,19,36,0.92)',
    borderColor: 'rgba(148,180,255,0.2)',
    textStyle: { color: '#e6ecf5' },
    formatter: ({ name, value }) => `${name}：${value}%`,
  },
  series: [{
    type: 'bar',
    data: props.data.map((d) => d.value),
    barWidth: 12,
    showBackground: true,
    backgroundStyle: { color: 'rgba(148,180,255,0.06)', borderRadius: 6 },
    itemStyle: {
      borderRadius: 6,
      color: {                                    // 纯配置写法的渐变，不需要引入 ECharts
        type: 'linear', x: 0, y: 0, x2: 1, y2: 0,
        colorStops: [
          { offset: 0, color: '#2dd4e6' },
          { offset: 0.55, color: '#4f7cff' },
          { offset: 1, color: '#8b7cf6' },
        ],
      },
      shadowBlur: 12,
      shadowColor: 'rgba(79,124,255,0.6)',
    },
    label: {
      show: true,
      position: 'right',
      formatter: '{c}%',
      color: '#e6ecf5',
      fontFamily: 'ui-monospace, Consolas, monospace',
      fontSize: 12,
    },
    animationDuration: 1200,
    animationEasing: 'cubicOut',
    animationDelay: (i) => i * 90,
  }],
}))
</script>

<template>
  <div class="h-full min-h-0 w-full"><LazyChart :option="option" /></div>
</template>
