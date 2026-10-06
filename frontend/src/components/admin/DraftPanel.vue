<!-- 处理一条草稿（阶段 6）：编辑（保存时重新审核）→ 新建入库 / 合并到已有资料（只加问法 / 用草稿替换内容）/ 放弃。
     还有"必须处理"的问题、或有没保存的修改时，入库按钮不可用；后端同样会再审核一次 -->
<script setup>
import { computed, ref, watch } from 'vue'
import { CATEGORY_LABEL, useAdminStore } from '@/stores/admin'
import PricingEditor from './PricingEditor.vue'
import TagInput from './TagInput.vue'

const props = defineProps({ draft: { type: Object, required: true } })
const emit = defineEmits(['updated'])
const admin = useAdminStore()

const TEXT = ['name', 'title', 'target_ages', 'pedagogy_highlight', 'body']
const form = ref(null)
const pricing = ref(null)
const busy = ref(false)
const error = ref('')
const notice = ref(null)        // { text, also: [...盲区], related: [...相关资料] }
const action = ref('')          // '' / 'import' / 'merge' / 'discard'
const code = ref('')
const inactive = ref(false)
const candidates = ref([])
const searchText = ref('')
const target = ref(null)        // 选中的合并目标（完整资料）
const mode = ref('questions')

const toYuan = (fen) => (fen / 100).toString()
const toFen = (yuan) => Math.round(Number(yuan) * 100)
const fill = (d) => {
  const e = d.entity
  form.value = { category: e.category, visibility: e.visibility, tags: [...e.tags], questions: [...e.questions],
    ...Object.fromEntries(TEXT.map((k) => [k, e[k] ?? ''])) }
  const p = e.attrs?.pricing
  pricing.value = p?.unitPriceFen
    ? { unitYuan: toYuan(p.unitPriceFen), packages: p.packages.map((x) => ({ sessions: x.sessions, totalYuan: toYuan(x.priceFen) })) }
    : null
  code.value = ''
  inactive.value = false
  action.value = ''
  target.value = null
  candidates.value = []
  searchText.value = e.name
  error.value = ''
}
watch(() => props.draft.draft_id, () => { notice.value = null; fill(props.draft) }, { immediate: true })

const body = () => {
  const attrs = { ...props.draft.entity.attrs }
  if (pricing.value) {
    attrs.pricing = { ...(attrs.pricing ?? {}), unitPriceFen: toFen(pricing.value.unitYuan),
      packages: pricing.value.packages.map((p) => ({ sessions: Number(p.sessions), priceFen: toFen(p.totalYuan) })) }
  } else delete attrs.pricing
  return { ...form.value, attrs }
}
const dirty = computed(() => {
  if (!form.value) return false
  const e = props.draft.entity
  const now = body()
  return TEXT.some((k) => now[k] !== (e[k] ?? '')) || now.category !== e.category || now.visibility !== e.visibility
    || JSON.stringify(now.tags) !== JSON.stringify(e.tags) || JSON.stringify(now.questions) !== JSON.stringify(e.questions)
    || JSON.stringify(now.attrs.pricing ?? null) !== JSON.stringify(e.attrs?.pricing ?? null)
})
const errors = computed(() => props.draft.issues.filter((i) => i.level === 'error'))
const warns = computed(() => props.draft.issues.filter((i) => i.level === 'warn'))
const pending = computed(() => props.draft.status === 'pending')
const duplicate = computed(() => props.draft.issues.find((i) => i.rule === 'duplicate'))

const run = async (fn) => {
  busy.value = true
  error.value = ''
  try { return await fn() } catch (e) { error.value = e.message } finally { busy.value = false }
}
const save = () => run(async () => { const d = await admin.saveDraft(props.draft.draft_id, body()); emit('updated', d); fill(d) })
const addPricing = () => { pricing.value = { unitYuan: '', packages: [{ sessions: 12, totalYuan: '' }] } }

const doImport = () => run(async () => {
  const r = await admin.importDraft(props.draft.draft_id, { code: code.value.trim() || null, active: !inactive.value })
  notice.value = { text: `已新建入库：${r.entity.code}「${r.entity.name}」${r.entity.is_active ? '，家长端已可检索' : '（未上架）'}`, also: r.also_answered, related: r.related }
  emit('updated', r.draft)
})

// ---------- 合并 ----------
const search = async () => {
  const found = await run(() => admin.candidates(searchText.value || props.draft.entity.name, 5))
  if (!found) return
  const dupId = duplicate.value?.entity_id
  candidates.value = dupId ? [...found.filter((c) => c.entity_id === dupId), ...found.filter((c) => c.entity_id !== dupId)] : found
}
const openMerge = async () => {
  action.value = 'merge'
  await search()
  const dupId = duplicate.value?.entity_id
  if (dupId) await pick({ entity_id: dupId })
}
const pick = (c) => run(async () => { target.value = await admin.getEntity(c.entity_id) })
const replaced = computed(() => target.value && [
  ['标题', target.value.title, props.draft.entity.title], ['适龄', target.value.target_ages, props.draft.entity.target_ages],
  ['正文', target.value.body, props.draft.entity.body], ['标签', target.value.tags.join('、'), props.draft.entity.tags.join('、')],
].filter(([, a, b]) => a !== b))
const doMerge = () => run(async () => {
  const r = await admin.mergeDraft(props.draft.draft_id, target.value.entity_id, mode.value)
  notice.value = { text: `已合并到 ${r.entity.code ?? ''}「${r.entity.name}」（${mode.value === 'replace' ? '内容已替换' : '已加问法'}）`, also: r.also_answered, related: r.related }
  emit('updated', r.draft)
})

const doDiscard = () => run(async () => emit('updated', await admin.discardDraft(props.draft.draft_id)))
const doRestore = () => run(async () => { const d = await admin.restoreDraft(props.draft.draft_id); emit('updated', d); fill(d) })
</script>

<template>
  <div v-if="form" class="space-y-3">
    <!-- 处理结果 -->
    <div v-if="notice" class="space-y-1.5 rounded-lg border border-signal-400/40 bg-signal-400/10 px-3 py-2 text-signal-400">
      <p>✓ {{ notice.text }}</p>
      <p v-if="notice.also.length" class="text-deck-300">这些盲区现在可能也能答上了，可以去「盲区补录」确认：{{ notice.also.map((m) => `「${m.query}」`).join('') }}</p>
      <div v-if="notice.related?.length" class="space-y-1 text-neon-orange">
        <p>这些资料也提到相关内容，请确认说法一致（比如时间、次数有没有变），需要的话一起修改：</p>
        <p v-for="r in notice.related" :key="r.entity_id" class="flex items-center gap-2">
          <span class="flex-1 truncate">{{ r.code }}「{{ r.name }}」</span>
          <button class="admin-btn" @click="admin.editEntity(r.entity_id)">去修改</button>
        </p>
      </div>
    </div>

    <!-- 已入库 / 已放弃 -->
    <div v-if="draft.status === 'imported'" class="flex items-center gap-2 rounded-lg bg-neon-violet/10 px-3 py-2 text-neon-violet">
      <span class="flex-1">已入库</span>
      <button class="admin-btn" @click="admin.editEntity(draft.entity_id)">去资料管理查看</button>
    </div>
    <div v-else-if="draft.status === 'discarded'" class="flex items-center gap-2 rounded-lg bg-deck-800 px-3 py-2 text-deck-300">
      <span class="flex-1">已放弃</span>
      <button class="admin-btn" :disabled="busy" @click="doRestore">撤销放弃</button>
    </div>

    <!-- 审核问题 -->
    <ul v-if="draft.issues.length" class="space-y-1">
      <li v-for="(i, n) in draft.issues" :key="n" class="rounded px-2 py-0.5"
          :class="i.level === 'error' ? 'bg-alert-400/15 text-alert-400' : 'bg-neon-orange/10 text-neon-orange'">
        {{ i.level === 'error' ? '必须处理' : '提醒' }}：{{ i.message }}
      </li>
    </ul>
    <p v-else class="rounded bg-signal-400/10 px-2 py-0.5 text-signal-400">审核没有发现问题（仍请核对内容是否与原文一致）</p>

    <!-- 编辑 -->
    <fieldset :disabled="!pending" class="space-y-2">
      <div class="grid grid-cols-[1fr_2fr] gap-2">
        <label class="space-y-1"><span class="text-deck-300">类别</span>
          <select v-model="form.category" class="admin-input w-full">
            <option v-for="(label, k) in CATEGORY_LABEL" :key="k" :value="k">{{ label }}</option>
          </select>
        </label>
        <label class="space-y-1"><span class="text-deck-300">名称（问答写成家长的问题）</span>
          <input v-model="form.name" maxlength="50" class="admin-input w-full" />
        </label>
      </div>
      <div class="grid grid-cols-2 gap-2">
        <label class="space-y-1"><span class="text-deck-300">标题 / 分类</span><input v-model="form.title" maxlength="100" class="admin-input w-full" /></label>
        <label class="space-y-1"><span class="text-deck-300">适合年龄</span><input v-model="form.target_ages" maxlength="30" class="admin-input w-full" /></label>
      </div>
      <label v-if="form.category === 'coach'" class="block space-y-1"><span class="text-deck-300">教学风格</span>
        <textarea v-model="form.pedagogy_highlight" rows="2" class="admin-input w-full resize-y" />
      </label>
      <label class="block space-y-1"><span class="text-deck-300">正文（不要写金额）</span>
        <textarea v-model="form.body" rows="4" maxlength="4000" class="admin-input w-full resize-y" />
      </label>
      <div class="space-y-1"><span class="text-deck-300">家长问法</span><TagInput v-model="form.questions" :max="20" /></div>
      <div class="space-y-1"><span class="text-deck-300">标签</span><TagInput v-model="form.tags" :max="10" :maxlength="20" /></div>
      <div v-if="form.category === 'course'" class="space-y-1">
        <span class="text-deck-300">价格</span>
        <PricingEditor v-if="pricing" v-model="pricing" />
        <button v-else type="button" class="admin-btn" @click="addPricing">+ 添加价格</button>
      </div>
      <label class="flex items-center gap-2"><span class="text-deck-300">可见性</span>
        <select v-model="form.visibility" class="admin-input"><option value="public">家长可见</option><option value="internal">仅内部</option></select>
      </label>
      <button v-if="pending" type="button" class="admin-btn" :disabled="busy || !dirty" @click="save">{{ dirty ? '保存修改并重新审核' : '没有修改' }}</button>
    </fieldset>

    <p v-if="error" class="text-alert-400">{{ error }}</p>

    <!-- 入库操作 -->
    <section v-if="pending" class="space-y-2 border-t border-deck-800 pt-3">
      <p v-if="dirty" class="text-neon-orange">有修改还没保存，请先保存（保存时重新审核）。</p>
      <p v-else-if="errors.length" class="text-alert-400">还有 {{ errors.length }} 个必须处理的问题，改完保存后才能入库。</p>
      <nav class="flex flex-wrap gap-2">
        <button class="admin-btn" :disabled="busy || dirty || !!errors.length" @click="action = 'import'">新建入库</button>
        <button class="admin-btn" :disabled="busy || dirty" @click="openMerge">合并到已有资料{{ duplicate ? '（推荐）' : '' }}</button>
        <button class="admin-btn !border-deck-700 !text-deck-300" :disabled="busy" @click="action = 'discard'">放弃</button>
      </nav>

      <!-- 新建入库 -->
      <div v-if="action === 'import'" class="space-y-2 rounded-lg bg-deck-800/60 p-3">
        <label class="flex items-center gap-2"><span class="w-12 text-deck-300">编号</span>
          <input v-model="code" maxlength="40" class="admin-input w-40 font-mono" :placeholder="draft.default_code" />
          <span class="text-deck-500">不填用 {{ draft.default_code }}</span>
        </label>
        <label class="flex items-center gap-2 text-deck-300"><input v-model="inactive" type="checkbox" /> 先不上架（入库后在资料管理里再上架）</label>
        <p v-if="warns.length" class="text-neon-orange">入库前请再看一眼：{{ warns.map((w) => w.message).join('；') }}</p>
        <button class="admin-btn" :disabled="busy || !!errors.length" @click="doImport">确认新建入库</button>
      </div>

      <!-- 合并 -->
      <div v-if="action === 'merge'" class="space-y-2 rounded-lg bg-deck-800/60 p-3">
        <form class="flex gap-2" @submit.prevent="search">
          <input v-model="searchText" class="admin-input flex-1" placeholder="换个关键词搜索资料" />
          <button class="admin-btn">搜索</button>
        </form>
        <button v-for="c in candidates" :key="c.entity_id" type="button"
                class="flex w-full items-center gap-2 rounded px-2 py-1 text-left"
                :class="target?.entity_id === c.entity_id ? 'bg-signal-400/15 text-signal-400' : 'hover:bg-deck-700/60'" @click="pick(c)">
          <span class="flex-1 truncate">{{ c.name }}</span>
          <span class="text-[10px] text-deck-500">{{ CATEGORY_LABEL[c.category] }} · {{ c.code }}</span>
          <span v-if="c.entity_id === duplicate?.entity_id" class="text-[10px] text-neon-orange">审核认为可能重复</span>
        </button>
        <template v-if="target">
          <div class="flex gap-4 pt-1 text-deck-300">
            <label class="flex items-center gap-1.5"><input v-model="mode" type="radio" value="questions" /> 只加问法（内容不变）</label>
            <label class="flex items-center gap-1.5"><input v-model="mode" type="radio" value="replace" /> 用草稿替换内容</label>
          </div>
          <p v-if="mode === 'questions'" class="text-deck-500">草稿的问法{{ draft.entity.category === 'faq' ? '（连同问题本身）' : '' }}会加为「{{ target.name }}」的后台触发词。</p>
          <div v-else class="space-y-1.5">
            <p class="text-neon-orange">「{{ target.name }}」的下列内容会换成草稿的{{ target.origin === 'file' ? '，来源变为「后台改过」，之后文件同步不再覆盖' : '' }}：</p>
            <p v-if="!replaced.length" class="text-deck-500">内容相同，只会合并问法。</p>
            <div v-for="[label, a, b] in replaced" :key="label" class="grid grid-cols-[3rem_1fr_1fr] gap-2">
              <span class="text-deck-500">{{ label }}</span>
              <span class="rounded bg-alert-400/10 px-1.5 text-deck-300 line-through decoration-alert-400/60">{{ a || '（空）' }}</span>
              <span class="rounded bg-signal-400/10 px-1.5 text-deck-100">{{ b || '（空）' }}</span>
            </div>
            <p v-if="errors.length" class="text-alert-400">还有必须处理的问题，不能替换内容。</p>
          </div>
          <button class="admin-btn" :disabled="busy || (mode === 'replace' && !!errors.length)" @click="doMerge">确认合并</button>
        </template>
      </div>

      <!-- 放弃 -->
      <div v-if="action === 'discard'" class="flex items-center gap-2 rounded-lg bg-deck-800/60 p-3">
        <span class="flex-1 text-alert-400">确定放弃这条草稿？（之后可以撤销）</span>
        <button class="admin-btn !border-alert-400/50 !text-alert-400" :disabled="busy" @click="doDiscard">确定</button>
        <button class="admin-btn !border-deck-700 !text-deck-300" @click="action = ''">取消</button>
      </div>
    </section>
  </div>
</template>
