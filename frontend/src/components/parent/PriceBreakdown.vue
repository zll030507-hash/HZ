<!-- 价格明细：课包价取自澄星知识库，折合每节由后端代码计算（backend/app/services/catalog.py），不由模型生成。
     早鸟立减是区间（200—500 元），无法确定金额，只展示优惠规则，不计算 -->
<script setup>
import { storeToRefs } from 'pinia'
import { useCatalogStore } from '@/stores/catalog'
import { formatYuan, yuan } from '@/utils/pricing'

const { course, trial, pricing } = storeToRefs(useCatalogStore())
</script>

<template>
  <section class="kiosk-card space-y-3 p-4 text-xs">
    <div class="flex items-center justify-between rounded-lg bg-ember-300/10 px-3 py-2">
      <span>体验课（{{ trial.duration }}，{{ trial.rule }}）</span>
      <span class="font-mono text-base font-bold text-ember-300">{{ yuan(trial.price) }}</span>
    </div>

    <p class="flex justify-between font-semibold">
      {{ course.name }} · 单次<span class="font-mono text-sm text-ember-300">{{ formatYuan(pricing.unitPriceFen) }}</span>
    </p>

    <div v-for="p in pricing.packages" :key="p.sessions" class="space-y-1 rounded-lg border border-ember-300/15 px-3 py-2">
      <p class="flex justify-between font-semibold">
        {{ p.sessions }} 次课包<span class="font-mono text-sm text-ember-300">{{ formatYuan(p.totalFen) }}</span>
      </p>
      <p class="flex justify-between text-ember-200/70">
        <span>折合每节</span><span class="font-mono">{{ formatYuan(p.perSessionFen) }}</span>
      </p>
    </div>

    <ul class="space-y-1 rounded-lg bg-ember-300/[0.06] px-3 py-2 text-ember-200/80">
      <li v-for="rule in pricing.promotions" :key="rule">· {{ rule }}</li>
    </ul>

    <p class="text-[10px] text-ember-200/50">{{ pricing.footnote }} · 演示数据</p>
  </section>
</template>
