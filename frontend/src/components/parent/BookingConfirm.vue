<!-- 预约成功卡：登记的是时间偏好，具体时段由顾问按实时排课确认 -->
<script setup>
import { useCatalogStore } from '@/stores/catalog'
import { maskPhone, useChatStore } from '@/stores/chat'

const chat = useChatStore()
const catalog = useCatalogStore()
</script>

<template>
  <section class="kiosk-card p-4">
    <p class="mb-3 flex items-center gap-2 font-semibold text-ember-300">
      <span class="flex h-6 w-6 items-center justify-center rounded-full bg-ember-300 text-sm text-ink-900 shadow-[0_0_12px_rgb(255_154_77/0.7)]">✓</span>
      已预约 9.9 元体验课
    </p>
    <dl class="grid grid-cols-[4.5em_1fr] gap-y-1.5 text-xs">
      <dt class="text-ember-200/60">课程</dt><dd>{{ catalog.course.name }}</dd>
      <dt class="text-ember-200/60">孩子年龄</dt><dd>{{ chat.ctx.age ?? '到店确认' }}</dd>
      <dt class="text-ember-200/60">时间偏好</dt><dd>{{ chat.ctx.slot }}</dd>
      <dt class="text-ember-200/60">联系电话</dt><dd class="font-mono">{{ maskPhone(chat.ctx.phone ?? '') }}</dd>
    </dl>
    <p class="mt-3 border-t border-ember-300/15 pt-2 text-[11px] text-ember-200/70">顾问会根据实时排课与您确认具体时间；上课请穿运动鞋和宽松衣服～</p>
  </section>
</template>
