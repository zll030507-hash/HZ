<!-- 上课时间：没有排课接口之前只登记时间偏好，不展示具体时段（澄星知识库：排课以实时接口为准，禁止把演示候选时段当成真实排课） -->
<script setup>
import { storeToRefs } from 'pinia'
import { useCatalogStore } from '@/stores/catalog'

const { course, timePreferences } = storeToRefs(useCatalogStore())
</script>

<template>
  <section class="kiosk-card p-4">
    <p class="mb-2 text-xs text-ember-200/80">{{ course.name }} · 每次 {{ course.duration }} · 可登记的时间偏好</p>
    <div class="grid grid-cols-2 gap-2">
      <span v-for="s in timePreferences" :key="s" class="rounded-lg border border-ember-300/25 bg-ember-300/[0.06] px-3 py-2 text-center text-xs">{{ s }}</span>
    </div>
    <p class="mt-2 text-[10px] text-ember-200/50">具体时间由顾问根据实时排课与您确认</p>
  </section>
</template>
