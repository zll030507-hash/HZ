<!-- 双端对话同步流：这位家长与 AI 顾问的对话记录，配色与 iPad 家长端呼应；LIVE 线索末尾显示"正在输入" -->
<script setup>
import { nextTick, ref, watch } from 'vue'

const props = defineProps({
  messages: { type: Array, required: true },
  typing: { type: [Boolean, String], default: false },   // 'advisor'：小智正在输入；'parent' 或 true：家长正在输入
})

// 模型对家长每一句的理解（docs/labeling-guide.md）→ 中文标签
const INTENT = { pain: '痛点', course: '课程', price: '价格', schedule: '时间', location: '校区', teacher: '师资',
  effect: '效果', policy: '政策', booking: '预约', answer: '回答', chitchat: '寒暄', other: '其他' }
const QTYPE = { fact: '事实', advice: '建议', process: '流程', complaint: '投诉', statement: '陈述' }
const TONE = { positive: '积极', neutral: '平静', anxious: '焦虑', doubtful: '怀疑', negative: '不满' }
const URGENCY = ['不急', '一般', '近期', '立即']
const RISK = { pii: '含个人信息', medical: '医疗相关', offtopic: '无关话题', inject: '越权指令', abuse: '不当言论' }
const tagsOf = (u) => [
  { k: '意图', v: INTENT[u.i] + (u.i2 ? ` + ${INTENT[u.i2]}` : '') },
  { k: '类型', v: QTYPE[u.q] },
  { k: '紧急', v: URGENCY[u.u], hot: u.u >= 2 },
  { k: '语气', v: TONE[u.t], hot: ['anxious', 'doubtful', 'negative'].includes(u.t) },
]

const box = ref(null)
// 切换线索或有新消息时滚到最新一条
watch(() => [props.messages.length, props.typing], async () => {
  await nextTick()
  if (box.value) box.value.scrollTop = box.value.scrollHeight
}, { immediate: true, flush: 'post' })
</script>

<template>
  <section class="glass-panel flex min-h-48 min-w-0 flex-col p-4">
    <h3 class="mb-3 flex items-baseline justify-between text-sm font-semibold">
      双端对话同步流<span class="font-mono text-[10px] font-normal uppercase tracking-[0.2em] text-deck-500">Conversation Mirror</span>
    </h3>
    <div ref="box" class="min-h-0 flex-1 space-y-2.5 overflow-y-auto pr-1">
      <template v-for="(m, i) in messages" :key="i">
      <div class="flex items-end gap-2" :class="m.role === 'parent' ? 'flex-row-reverse' : ''">
        <span
          v-if="m.role === 'advisor'"
          class="flex h-6 w-6 shrink-0 items-center justify-center rounded-full bg-gradient-to-br from-ember-200 to-ember-500 text-[11px] font-semibold text-ink-900 ring-2 ring-ink-900"
        >智</span>
        <p
          class="max-w-[78%] rounded-2xl px-3 py-2 text-xs leading-relaxed"
          :class="m.role === 'advisor'
            ? 'rounded-bl-sm border border-ember-300/25 bg-ink-900 text-ember-100'
            : 'rounded-br-sm bg-gradient-to-br from-ember-300 to-ember-500 text-ink-900'"
        >{{ m.text }}</p>
        <span class="shrink-0 font-mono text-[10px] text-deck-500">{{ m.time }}</span>
      </div>
      <!-- AI 对这句话的理解：意图 / 类型 / 紧急 / 语气 + 风险与转人工 -->
      <div v-if="m.role === 'parent' && m.u" class="-mt-1 flex flex-wrap justify-end gap-1 pr-10">
        <span
          v-for="t in tagsOf(m.u)" :key="t.k"
          class="rounded border px-1.5 py-px font-mono text-[10px]"
          :class="t.hot ? 'border-neon-orange/40 text-neon-orange' : 'border-signal-400/30 text-signal-400/90'"
        ><span class="text-deck-500">{{ t.k }}</span> {{ t.v }}</span>
        <span v-for="r in m.u.r" :key="r" class="rounded bg-alert-400/15 px-1.5 py-px text-[10px] text-alert-400">⚠ {{ RISK[r] }}</span>
        <span v-if="m.u.h" class="rounded bg-neon-orange/20 px-1.5 py-px text-[10px] text-neon-orange">转人工</span>
      </div>
      </template>
      <div v-if="typing === 'advisor'" class="flex items-center gap-2">
        <span class="flex h-6 w-6 shrink-0 items-center justify-center rounded-full bg-gradient-to-br from-ember-200 to-ember-500 text-[11px] font-semibold text-ink-900 ring-2 ring-ink-900">智</span>
        <span class="flex items-center gap-1 rounded-full border border-ember-300/25 bg-ink-900 px-3 py-1.5 text-[11px] text-ember-200">
          小智正在输入
          <span v-for="i in 3" :key="i" class="h-1 w-1 rounded-full bg-ember-300 animate-typing" :style="{ animationDelay: `${i * 0.15}s` }" />
        </span>
      </div>
      <div v-else-if="typing" class="flex justify-end">
        <span class="flex items-center gap-1 rounded-full bg-ember-400/15 px-3 py-1.5 text-[11px] text-ember-300">
          家长正在输入
          <span v-for="i in 3" :key="i" class="h-1 w-1 rounded-full bg-ember-300 animate-typing" :style="{ animationDelay: `${i * 0.15}s` }" />
        </span>
      </div>
    </div>
  </section>
</template>
