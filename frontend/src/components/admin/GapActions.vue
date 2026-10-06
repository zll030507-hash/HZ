<!-- 处理一条盲区：写答案（知识库真的没有）/ 关联已有资料（有答案，只是说法没匹配上）/ 忽略（无关或恶意）。
     处理后列出"可能也已解决"的其他盲区，只提示，由教务逐条确认 -->
<script setup>
import { ref, watch } from 'vue'
import { CATEGORY_LABEL, FAQ_LABELS, useAdminStore } from '@/stores/admin'
import TagInput from './TagInput.vue'

const props = defineProps({ gap: { type: Object, required: true } })
const admin = useAdminStore()

const mode = ref('answer')
const form = ref({})
const candidates = ref([])
const searchText = ref('')
const busy = ref(false)
const error = ref('')
const done = ref(null)          // { text, also: [...] }
const confirmIgnore = ref(false)
const existing = ref(null)      // 写答案时发现已有同一问题的问答

const reset = () => {
  form.value = { question: props.gap.query.slice(0, 50), label: '后台补录', answer: '', extra: [] }
  mode.value = 'answer'
  error.value = ''
  done.value = null
  confirmIgnore.value = false
  existing.value = null
  searchText.value = props.gap.query
  candidates.value = []
}
watch(() => props.gap.id, reset, { immediate: true })

const search = async (k = 3) => {
  error.value = ''
  try {
    const found = await admin.candidates(searchText.value || props.gap.query, k)
    const pinned = existing.value                         // 已有的同一问题问答排第一位
    candidates.value = pinned ? [pinned, ...found.filter((c) => c.entity_id !== pinned.entity_id)] : found
  } catch (e) { error.value = e.message }
}
watch(mode, (m) => { if (m === 'link' && !candidates.value.length) search(3) })

const run = async (action, successText) => {
  busy.value = true
  error.value = ''
  try {
    const r = await action()
    done.value = { text: successText, also: r?.also_answered ?? [] }
  } catch (e) {
    error.value = e.message
    if (e.existing) existing.value = { ...e.existing, score: null, pinned: true }
  } finally { busy.value = false }
}
const submitAnswer = () => run(() => admin.answerGap(props.gap.id, {
  question: form.value.question || null, answer: form.value.answer, label: form.value.label,
  extra_questions: form.value.extra,
}), '已生成一条问答，家长再问就能答上')
const goLink = () => { error.value = ''; candidates.value = []; mode.value = 'link' }
const link = (c) => run(() => admin.linkGap(props.gap.id, c.entity_id), `已关联到「${c.name}」，家长原话已加为触发词`)
const ignore = () => run(() => admin.ignoreGap(props.gap.id), '已忽略（删除）这条盲区')

const alsoLink = async (m) => {
  try { await admin.linkGap(m.gap_id, m.entity_id); m.handled = '已关联' } catch (e) { error.value = e.message }
}
const alsoResolve = async (m) => {
  try { await admin.resolveGap(m.gap_id); m.handled = '已标为解决' } catch (e) { error.value = e.message }
}
</script>

<template>
  <div class="flex h-full min-h-0 flex-col gap-3">
    <header>
      <p class="text-[11px] text-deck-500">处理这条盲区</p>
      <p class="mt-0.5 text-sm font-semibold text-deck-100">「{{ gap.query }}」<span class="ml-2 font-mono text-[11px] font-normal text-alert-400">{{ gap.count }} 次</span></p>
    </header>

    <!-- 处理完成 -->
    <div v-if="done" class="space-y-3 overflow-y-auto">
      <p class="rounded-lg border border-signal-400/40 bg-signal-400/10 px-3 py-2 text-xs text-signal-400">✓ {{ done.text }}</p>
      <div v-if="done.also.length" class="space-y-2">
        <p class="text-xs text-deck-300">下面这些盲区现在可能也能答上了（只是提示，请逐条确认）：</p>
        <div v-for="m in done.also" :key="m.gap_id" class="flex items-center gap-2 rounded-lg bg-deck-800/60 px-3 py-2 text-xs">
          <span class="min-w-0 flex-1 truncate">「{{ m.query }}」→ {{ m.name }}</span>
          <span v-if="m.handled" class="text-signal-400">{{ m.handled }}</span>
          <template v-else>
            <button class="admin-btn" @click="alsoLink(m)">一并关联</button>
            <button class="admin-btn !border-deck-700 !text-deck-300" @click="alsoResolve(m)">标为已解决</button>
          </template>
        </div>
      </div>
      <p v-if="error" class="text-xs text-alert-400">{{ error }}</p>
    </div>

    <template v-else>
      <nav class="flex gap-1.5 text-xs">
        <button v-for="[k, label] in [['answer', '写答案'], ['link', '关联已有资料'], ['ignore', '忽略']]" :key="k"
                class="rounded-full border px-3 py-1 transition"
                :class="mode === k ? 'border-signal-400/60 bg-signal-400/10 text-signal-400' : 'border-deck-700 text-deck-300 hover:text-deck-100'"
                @click="mode = k">{{ label }}</button>
      </nav>

      <!-- 写答案 -->
      <form v-if="mode === 'answer'" class="min-h-0 flex-1 space-y-2.5 overflow-y-auto pr-1" @submit.prevent="submitAnswer">
        <p class="text-[11px] text-deck-500">知识库里确实没有答案时用：生成一条新的问答。</p>
        <label class="block space-y-1 text-xs"><span class="text-deck-300">问题（家长看到的是答案，问题用于匹配；最多 50 字）</span>
          <input v-model="form.question" maxlength="50" class="admin-input w-full" required />
        </label>
        <label class="block space-y-1 text-xs"><span class="text-deck-300">分类（显示在出处里）</span>
          <select v-model="form.label" class="admin-input w-full"><option v-for="l in FAQ_LABELS" :key="l">{{ l }}</option></select>
        </label>
        <label class="block space-y-1 text-xs"><span class="text-deck-300">答案（不要写金额，价格由价格卡给出）</span>
          <textarea v-model="form.answer" rows="4" maxlength="4000" class="admin-input w-full resize-y" required />
        </label>
        <div class="space-y-1 text-xs"><span class="text-deck-300">补充问法（可选，家长可能的其他说法）</span>
          <TagInput v-model="form.extra" :max="10" placeholder="例如：开发票，回车添加" />
        </div>
        <p v-if="error" class="text-xs text-alert-400">{{ error }}</p>
        <div class="flex flex-wrap gap-2">
          <button class="admin-btn" :disabled="busy || !form.answer.trim()">{{ busy ? '提交中…' : '生成问答' }}</button>
          <button v-if="existing && error" type="button" class="admin-btn" @click="goLink">改为关联「{{ existing.name }}」</button>
          <button v-if="existing && error" type="button" class="admin-btn !border-deck-700 !text-deck-300"
                  @click="admin.editEntity(existing.entity_id)">去资料管理修改答案</button>
        </div>
      </form>

      <!-- 关联已有资料 -->
      <div v-else-if="mode === 'link'" class="min-h-0 flex-1 space-y-2.5 overflow-y-auto pr-1">
        <p class="text-[11px] text-deck-500">知识库里有答案、只是家长的说法没匹配上时用：家长原话会加为这条资料的触发词。</p>
        <form class="flex gap-2" @submit.prevent="search(5)">
          <input v-model="searchText" class="admin-input flex-1" placeholder="换个关键词搜索资料" />
          <button class="admin-btn">搜索</button>
        </form>
        <p v-if="!candidates.length" class="text-xs text-deck-500">没有找到候选资料，可以换个关键词。</p>
        <div v-for="c in candidates" :key="c.entity_id" class="flex items-start gap-3 rounded-lg bg-deck-800/60 px-3 py-2 text-xs">
          <div class="min-w-0 flex-1">
            <p class="font-medium text-deck-100">
              {{ c.name }}
              <span class="ml-1 text-[10px] text-deck-500">{{ CATEGORY_LABEL[c.category] }} · {{ c.code }}<template v-if="c.score != null"> · 匹配度 {{ Math.round(c.score * 100) }}%</template></span>
              <span v-if="c.pinned" class="ml-1 rounded bg-signal-400/15 px-1 text-[10px] text-signal-400">同一问题的已有问答</span>
              <span v-if="c.is_active === false" class="ml-1 rounded bg-alert-400/15 px-1 text-[10px] text-alert-400">已下架，先上架再关联</span>
              <span v-if="!c.public" class="ml-1 rounded bg-alert-400/15 px-1 text-[10px] text-alert-400">仅内部可见，家长看不到</span>
            </p>
            <p class="mt-0.5 truncate text-deck-500">{{ c.snippet }}</p>
          </div>
          <button class="admin-btn shrink-0" :disabled="busy" @click="link(c)">关联</button>
        </div>
        <p v-if="error" class="text-xs text-alert-400">{{ error }}</p>
      </div>

      <!-- 忽略 -->
      <div v-else class="space-y-2.5">
        <p class="text-xs text-deck-300">无关或恶意的问题（如"Wi-Fi 密码多少"）可以忽略：这条盲区会被删除，不生成任何资料。</p>
        <button v-if="!confirmIgnore" class="admin-btn !border-alert-400/50 !text-alert-400" @click="confirmIgnore = true">忽略这条</button>
        <div v-else class="flex items-center gap-2 text-xs">
          <span class="text-alert-400">确定删除这条盲区？</span>
          <button class="admin-btn !border-alert-400/50 !text-alert-400" :disabled="busy" @click="ignore">确定</button>
          <button class="admin-btn !border-deck-700 !text-deck-300" @click="confirmIgnore = false">取消</button>
        </div>
        <p v-if="error" class="text-xs text-alert-400">{{ error }}</p>
      </div>
    </template>
  </div>
</template>
