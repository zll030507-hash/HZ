<!-- 生成式方案卡（Generative UI）：老师画像 + 课程目标 + 体验价 + 锁定按钮。数据来自澄星知识库（虚构），头像为插画，不使用真人照片 -->
<script setup>
import { storeToRefs } from 'pinia'
import { useCatalogStore } from '@/stores/catalog'
import { useChatStore } from '@/stores/chat'
import { yuan } from '@/utils/pricing'

const chat = useChatStore()
const { coach, course, trial } = storeToRefs(useCatalogStore())
</script>

<template>
  <section class="kiosk-card overflow-hidden">
    <div class="flex items-center gap-3 border-b border-ember-300/15 bg-gradient-to-r from-ember-500/20 to-transparent px-4 py-3">
      <!-- 插画风格头像 -->
      <span class="relative flex h-12 w-12 shrink-0 items-center justify-center rounded-full bg-gradient-to-br from-ember-300 to-ember-600 text-lg font-bold text-ink-900 ring-2 ring-ember-200/70">
        {{ coach.initial }}
        <svg viewBox="0 0 24 24" class="absolute -bottom-1 -right-1 h-5 w-5 rounded-full bg-ink-900 p-0.5 text-ember-300" fill="none" stroke="currentColor" stroke-width="2" aria-hidden="true">
          <circle cx="12" cy="12" r="9" /><path d="M12 3v18M3 12h18" />
        </svg>
      </span>
      <div class="min-w-0">
        <p class="text-sm font-semibold">{{ coach.name }} · 教龄 {{ coach.years }}</p>
        <p class="truncate text-xs text-ember-200/80">{{ coach.title }}</p>
        <p class="mt-1 flex flex-wrap gap-1">
          <span v-for="c in coach.certs" :key="c" class="rounded-full bg-ember-300/10 px-2 py-0.5 text-[10px] text-ember-200">{{ c }}</span>
        </p>
      </div>
    </div>

    <div class="space-y-2.5 px-4 py-3">
      <div class="flex items-baseline justify-between gap-2">
        <p class="font-semibold text-ember-100">{{ course.name }}</p>
        <span class="shrink-0 text-[11px] text-ember-200/70">{{ course.ages }} · {{ course.classSize }} · {{ course.duration }}</span>
      </div>
      <ul class="space-y-1">
        <li v-for="h in course.highlights" :key="h" class="flex gap-2 text-xs text-ember-100/90">
          <span class="text-ember-300">✓</span>{{ h }}
        </li>
      </ul>
      <div class="flex items-center justify-between gap-3 border-t border-ember-300/15 pt-3">
        <div>
          <p class="text-[11px] text-ember-200/70">体验课 · {{ trial.duration }} · 含{{ trial.includes }}</p>
          <p class="font-mono text-2xl font-bold text-ember-300 [text-shadow:0_0_14px_rgb(255_154_77/0.7)]">{{ yuan(trial.price) }}</p>
        </div>
        <button
          class="shrink-0 rounded-full bg-gradient-to-r from-ember-300 to-ember-500 px-4 py-2 text-sm font-semibold text-ink-900 shadow-[0_0_14px_rgb(255_154_77/0.6)] hover:brightness-110 disabled:opacity-50"
          :disabled="chat.busy"
          @click="chat.choose({ label: '锁定体验课', next: 'lead_form' })"
        >锁定体验课</button>
      </div>
      <p class="text-right text-[10px] text-ember-200/50">演示数据</p>
    </div>
  </section>
</template>
