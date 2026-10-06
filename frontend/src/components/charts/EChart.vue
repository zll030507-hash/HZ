<!-- ECharts 画布：集中注册用到的图表模块。由 LazyChart 延迟加载，ECharts 不进入首屏代码 -->
<script setup>
import VChart from 'vue-echarts'
import { use } from 'echarts/core'
import { CanvasRenderer } from 'echarts/renderers'
import { BarChart, RadarChart } from 'echarts/charts'
import { GridComponent, TooltipComponent } from 'echarts/components'

use([CanvasRenderer, BarChart, RadarChart, GridComponent, TooltipComponent])

defineProps({ option: { type: Object, required: true } })
</script>

<template>
  <VChart :option="option" autoresize class="h-full w-full" />
</template>
