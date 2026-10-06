<!-- 单客攻单视图：顶部线索信息 + 学情画像 / BANT 雷达 + 30 秒攻单建议 + 对话同步流 -->
<script setup>
import { useLeadStore } from '@/stores/leads'
import ProfileCard from './ProfileCard.vue'
import BantRadar from './BantRadar.vue'
import PlaybookCard from './PlaybookCard.vue'
import ConversationMirror from './ConversationMirror.vue'

defineProps({
  lead: { type: Object, required: true },
  detail: { type: Object, required: true },
})
const store = useLeadStore()
</script>

<template>
  <div class="flex h-full min-h-0 flex-col">
    <header class="mb-4 flex flex-wrap items-center gap-x-3 gap-y-2">
      <button
        class="rounded-full border border-deck-700 px-3 py-1 text-xs text-deck-300 hover:border-signal-400/50 hover:text-deck-100"
        title="也可以按 Esc 返回"
        @click="store.clear()"
      >← 返回全盘看板</button>
      <h2 class="neon-text text-sm font-semibold">单客攻单 · {{ lead.title }}</h2>
      <span class="font-mono text-[11px] text-deck-300">{{ lead.grade }} 级 · {{ lead.score }} 分 · {{ lead.stage }} · {{ lead.channel }}</span>
      <span v-if="lead.status === 'live'" class="ml-auto flex items-center gap-1.5">
        <span
          class="rounded-full border px-2 py-0.5 text-[10px]"
          :class="lead.engine === 'llm' ? 'border-neon-violet/50 text-neon-violet' : 'border-deck-700 text-deck-300'"
          :title="lead.engine === 'llm' ? '这一轮由千问模型理解家长的话' : '模型不可用，这一轮由剧本关键词兜底'"
        >{{ lead.engine === 'llm' ? 'AI 语义理解' : '剧本模式' }}</span>
        <span class="rounded-full border border-signal-400/40 px-2 py-0.5 text-[10px] text-signal-400">实时会话</span>
      </span>
      <span v-else class="ml-auto rounded-full border border-deck-700 px-2 py-0.5 text-[10px] text-deck-300">演示数据</span>
    </header>

    <div class="flex min-h-0 flex-1 flex-col gap-3 overflow-y-auto pr-1">
      <div class="grid shrink-0 grid-cols-1 gap-3 xl:grid-cols-2">
        <ProfileCard :lead="lead" :detail="detail" />
        <BantRadar :lead="lead" />
      </div>
      <PlaybookCard v-if="detail.playbook" class="shrink-0" :playbook="detail.playbook" />
      <section v-else class="glass-panel shrink-0 space-y-2.5 p-4">
        <p class="flex items-center gap-2 text-sm font-semibold text-alert-400/80">
          30 秒极速攻单建议
          <span class="flex gap-0.5">
            <span v-for="i in 3" :key="i" class="h-1 w-1 rounded-full bg-alert-400 animate-typing" :style="{ animationDelay: `${i * 0.15}s` }" />
          </span>
        </p>
        <p class="text-xs text-deck-500">正在收集信息，家长查看方案后自动生成</p>
        <div class="shimmer h-2 w-2/3 rounded" />
        <div class="shimmer h-2 w-1/2 rounded" />
      </section>
      <ConversationMirror class="flex-1" :messages="detail.conversation" :typing="detail.typing" />
    </div>
  </div>
</template>
