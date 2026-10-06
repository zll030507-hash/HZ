<!-- 审核入库抽屉（阶段 5 解析结果 + 阶段 6 人工确认）：左边草稿按处理情况分组，右边处理选中的一条；原文可展开对照 -->
<script setup>
import { computed, onMounted, ref } from 'vue'
import { CATEGORY_LABEL, useAdminStore } from '@/stores/admin'
import DraftPanel from './DraftPanel.vue'

const props = defineProps({ file: { type: Object, required: true } })
const emit = defineEmits(['close'])
const admin = useAdminStore()
const data = ref(null)
const error = ref('')
const showText = ref(false)
const selectedId = ref(null)

onMounted(async () => {
  try {
    data.value = await admin.parseResult(props.file.file_id)
    selectedId.value = groups.value.flatMap((g) => g.items)[0]?.draft_id ?? null
  } catch (e) { error.value = e.message }
})

const groupOf = (d) => d.status !== 'pending' ? d.status
  : d.issues.some((i) => i.level === 'error') ? 'error' : d.issues.length ? 'warn' : 'clean'
const GROUPS = [['error', '有必须处理的问题', 'text-alert-400'], ['warn', '只有提醒', 'text-neon-orange'],
  ['clean', '没有发现问题', 'text-signal-400'], ['imported', '已入库', 'text-neon-violet'], ['discarded', '已放弃', 'text-deck-500']]
const groups = computed(() => GROUPS.map(([key, label, color]) => ({
  key, label, color, items: (data.value?.drafts ?? []).filter((d) => groupOf(d) === key),
})).filter((g) => g.items.length))
const selected = computed(() => data.value?.drafts.find((d) => d.draft_id === selectedId.value))
const left = computed(() => (data.value?.drafts ?? []).filter((d) => d.status === 'pending').length)

const onUpdated = (d) => {
  const i = data.value.drafts.findIndex((x) => x.draft_id === d.draft_id)
  if (i >= 0) data.value.drafts[i] = d
}
</script>

<template>
  <div class="absolute inset-0 z-20 flex justify-end bg-deck-950/50 backdrop-blur-[2px]" @click.self="emit('close')">
    <aside class="glass-panel flex h-full w-full max-w-5xl flex-col !rounded-r-none p-4 text-xs">
      <header class="mb-3 flex items-start gap-2">
        <div class="min-w-0 flex-1">
          <p class="text-[11px] text-deck-500">审核入库 · 逐条核对草稿与原文，处理完必须处理的问题后再入库</p>
          <p class="mt-0.5 truncate text-sm font-semibold text-deck-100">{{ file.original_name }}
            <span v-if="data" class="ml-2 text-[11px] font-normal text-deck-500">共 {{ data.drafts.length }} 条，待处理 {{ left }} 条</span>
          </p>
        </div>
        <button class="admin-btn !border-deck-700 !text-deck-300" @click="emit('close')">关闭</button>
      </header>

      <p v-if="error" class="text-alert-400">{{ error }}</p>
      <p v-else-if="!data" class="text-deck-500">读取中…</p>
      <div v-else class="flex min-h-0 flex-1 flex-col gap-3">
        <p v-if="file.error" class="rounded-lg bg-deck-800/60 px-3 py-1.5 text-deck-300">文件说明：{{ file.error }}</p>
        <div class="grid min-h-0 flex-1 grid-cols-[16rem_1fr] gap-3">
          <!-- 草稿列表 -->
          <nav class="min-h-0 space-y-3 overflow-y-auto pr-1">
            <div v-for="g in groups" :key="g.key" class="space-y-1">
              <p class="text-[11px]" :class="g.color">{{ g.label }}（{{ g.items.length }}）</p>
              <button v-for="d in g.items" :key="d.draft_id" class="flex w-full items-center gap-1.5 rounded-lg px-2 py-1.5 text-left transition"
                      :class="selectedId === d.draft_id ? 'bg-signal-400/15 text-signal-400' : 'bg-deck-800/50 text-deck-100 hover:bg-deck-800'"
                      @click="selectedId = d.draft_id">
                <span class="shrink-0 rounded bg-deck-700/70 px-1 text-[10px] text-deck-300">{{ CATEGORY_LABEL[d.entity.category] }}</span>
                <span class="min-w-0 flex-1 truncate">{{ d.entity.name }}</span>
                <span class="shrink-0 text-[10px] text-deck-500">{{ d.source }}</span>
              </button>
            </div>
          </nav>
          <!-- 处理选中的一条 -->
          <div class="min-h-0 overflow-y-auto pr-1">
            <DraftPanel v-if="selected" :draft="selected" @updated="onUpdated" />
          </div>
        </div>
        <div class="rounded-lg border border-deck-800">
          <button class="w-full px-3 py-2 text-left text-deck-300 hover:text-deck-100" @click="showText = !showText">
            {{ showText ? '▾' : '▸' }} 识别出的原文（手机号等已打码），用来和草稿对照
          </button>
          <pre v-if="showText" class="max-h-64 overflow-y-auto whitespace-pre-wrap border-t border-deck-800 px-3 py-2 font-sans text-deck-300">{{ data.text }}<template v-if="data.textTruncated">
…（只显示前 2 万字）</template></pre>
        </div>
      </div>
    </aside>
  </div>
</template>
