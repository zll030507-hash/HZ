<!-- 全盘经营转化看板：演示基数（data/demo/overview.json）+ 本房间的实时累计 -->
<script setup>
import { useOverviewStore } from '@/stores/overview'
import KpiCard from './KpiCard.vue'
import FocusChart from './FocusChart.vue'
import FunnelPanel from './FunnelPanel.vue'
import MissAlert from './MissAlert.vue'

const overview = useOverviewStore()
</script>

<template>
  <div class="flex h-full min-h-0 flex-col">
    <header class="mb-4 flex items-center justify-between gap-2">
      <div class="flex items-baseline gap-3">
        <h2 class="neon-text text-sm font-semibold">全盘经营转化看板</h2>
        <span class="font-mono text-[10px] uppercase tracking-[0.2em] text-deck-500">Overview</span>
      </div>
      <span class="rounded-full border border-deck-700 px-2 py-0.5 text-[10px] text-deck-300">演示数据</span>
    </header>

    <div class="flex min-h-0 flex-1 flex-col gap-3 overflow-y-auto pr-1">
      <!-- 4 张核心指标卡 -->
      <div class="grid shrink-0 grid-cols-2 gap-3 xl:grid-cols-4">
        <KpiCard v-for="k in overview.kpis" :key="k.key" :kpi="k" />
      </div>

      <!-- 关注焦点分布 / 转化漏斗 -->
      <div class="grid min-h-56 flex-1 grid-cols-1 gap-3 xl:grid-cols-2">
        <section class="glass-panel flex min-h-56 flex-col p-4">
          <h3 class="mb-2 flex items-baseline justify-between text-sm font-semibold">
            家长关注焦点分布<span class="font-mono text-[10px] font-normal uppercase tracking-[0.2em] text-deck-500">Focus</span>
          </h3>
          <FocusChart class="min-h-0 flex-1" :data="overview.focus" />
        </section>
        <section class="glass-panel flex min-h-56 flex-col p-4">
          <h3 class="mb-2 flex items-baseline justify-between text-sm font-semibold">
            转化漏斗<span class="font-mono text-[10px] font-normal uppercase tracking-[0.2em] text-deck-500">Funnel</span>
          </h3>
          <FunnelPanel class="min-h-0 flex-1" :data="overview.funnel" />
        </section>
      </div>

      <!-- 知识库未命中预警 -->
      <MissAlert class="shrink-0" :data="overview.misses" />
    </div>
  </div>
</template>
