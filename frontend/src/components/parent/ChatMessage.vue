<!-- 一条对话消息：顾问在左（黑蓝气泡），家长在右（浅橙气泡）；顾问消息打完字后，在气泡下方挂载卡片 -->
<script setup>
import CoachSolutionCard from './CoachSolutionCard.vue'
import PriceBreakdown from './PriceBreakdown.vue'
import SlotsCard from './SlotsCard.vue'
import LeadForm from './LeadForm.vue'
import BookingConfirm from './BookingConfirm.vue'

defineProps({ message: { type: Object, required: true } })

const CARDS = { solution: CoachSolutionCard, price: PriceBreakdown, slots: SlotsCard, form: LeadForm, booked: BookingConfirm }
</script>

<template>
  <div v-if="message.role === 'advisor'" class="flex animate-msg-in items-start gap-3">
    <span class="flex h-9 w-9 shrink-0 items-center justify-center rounded-full bg-gradient-to-br from-ember-200 to-ember-500 text-sm font-semibold text-ink-900 shadow-[0_0_14px_rgb(255_154_77/0.6)] ring-2 ring-ink-900">智</span>
    <div class="min-w-0 max-w-[85%] space-y-2.5">
      <p class="rounded-2xl rounded-tl-sm border border-ember-300/25 bg-ink-900/85 px-4 py-3 text-sm leading-relaxed text-ember-100 shadow-[0_8px_24px_-8px_rgb(15_26_49/0.6),0_0_16px_-4px_rgb(255_154_77/0.35)] backdrop-blur-md">
        {{ message.text }}<span v-if="!message.done" class="ml-0.5 inline-block h-4 w-0.5 translate-y-0.5 animate-pulse bg-ember-300" />
      </p>
      <!-- 知识库回答的出处：说明答案来自机构资料，而不是 AI 编的 -->
      <p v-if="message.done && message.source" class="animate-msg-in pl-1 text-[10px] text-ink-900/70">
        资料来源：机构知识库 · {{ message.source }}
      </p>
      <component :is="CARDS[message.card]" v-if="message.card" class="animate-msg-in" />
    </div>
  </div>

  <p v-else-if="message.role === 'system'" class="animate-msg-in text-center text-[11px] text-ink-900/70">
    {{ message.text }}
  </p>

  <div v-else class="flex animate-msg-in justify-end">
    <p class="max-w-[80%] rounded-2xl rounded-tr-sm bg-ember-100/90 px-4 py-2.5 text-sm leading-relaxed text-ink-900 shadow-md ring-1 ring-ink-900/20">
      {{ message.text }}
    </p>
  </div>
</template>
