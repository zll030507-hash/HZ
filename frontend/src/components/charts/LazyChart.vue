<!-- 延迟加载的图表：首屏先显示流光占位，ECharts 下载完成后再渲染 -->
<script setup>
import { defineAsyncComponent, h } from 'vue'

defineProps({ option: { type: Object, required: true } })

const EChart = defineAsyncComponent({
  loader: () => import('./EChart.vue'),
  loadingComponent: { render: () => h('div', { class: 'shimmer h-full w-full rounded-lg opacity-60' }) },
  delay: 0,
})
</script>

<template>
  <EChart :option="option" />
</template>
