<!-- 资料编辑抽屉：基本信息、价格（课程）、触发词（来自文件的只读，后台的可增删）、上下架、删除（只限后台新增）。
     target = { id } 编辑已有资料 / { category } 新增资料。价格以"元"输入，保存时换算成"分" -->
<script setup>
import { computed, onMounted, ref } from 'vue'
import { CATEGORY_LABEL, ORIGIN_LABEL, useAdminStore } from '@/stores/admin'
import PricingEditor from './PricingEditor.vue'
import TagInput from './TagInput.vue'

const props = defineProps({ target: { type: Object, required: true } })
const emit = defineEmits(['close'])
const admin = useAdminStore()

const TEXT = ['name', 'title', 'target_ages', 'pedagogy_highlight', 'body']
const LABELS = { name: '名称', title: '标题 / 目标', target_ages: '适合年龄', pedagogy_highlight: '风格 / 理念', body: '正文' }

const original = ref(null)
const form = ref(null)
const pricing = ref(null)           // { unitYuan, packages: [{ sessions, totalYuan }] }，只有集体课有
const busy = ref(false)
const error = ref('')
const saved = ref('')
const confirmDelete = ref(false)
const isNew = computed(() => !props.target.id)
const category = computed(() => original.value?.category ?? props.target.category)

const toYuan = (fen) => (fen / 100).toString()
const toFen = (yuan) => Math.round(Number(yuan) * 100)

const fill = (e) => {
  original.value = e
  form.value = { code: e.code ?? '', visibility: e.visibility ?? 'public', tags: [...(e.tags ?? [])],
    admin_questions: [...(e.admin_questions ?? [])], ...Object.fromEntries(TEXT.map((k) => [k, e[k] ?? ''])) }
  const p = e.attrs?.pricing
  pricing.value = p?.unitPriceFen
    ? { unitYuan: toYuan(p.unitPriceFen), packages: p.packages.map((x) => ({ sessions: x.sessions, totalYuan: toYuan(x.priceFen) })) }
    : null
}
onMounted(async () => {
  if (isNew.value) { fill({ category: props.target.category }); return }
  try { fill(await admin.getEntity(props.target.id)) } catch (e) { error.value = e.message }
})

const pricingFen = () => ({
  unitPriceFen: toFen(pricing.value.unitYuan),
  packages: pricing.value.packages.map((p) => ({ sessions: Number(p.sessions), priceFen: toFen(p.totalYuan) })),
})
const changes = computed(() => {
  if (!form.value || isNew.value) return {}
  const out = {}
  for (const k of TEXT) if (form.value[k] !== (original.value[k] ?? '')) out[k] = form.value[k]
  if (JSON.stringify(form.value.tags) !== JSON.stringify(original.value.tags)) out.tags = form.value.tags
  if (JSON.stringify(form.value.admin_questions) !== JSON.stringify(original.value.admin_questions)) out.admin_questions = form.value.admin_questions
  if (form.value.visibility !== original.value.visibility) out.visibility = form.value.visibility
  if (pricing.value && JSON.stringify(pricingFen()) !== JSON.stringify({
    unitPriceFen: original.value.attrs.pricing.unitPriceFen,
    packages: original.value.attrs.pricing.packages.map((p) => ({ sessions: p.sessions, priceFen: p.priceFen })),
  })) out.attrs = { ...original.value.attrs, pricing: pricingFen() }
  return out
})
const contentChanged = computed(() => Object.keys(changes.value).some((k) => k !== 'admin_questions'))
const willMarkEdited = computed(() => original.value?.origin === 'file' && contentChanged.value)

const act = async (action, message) => {
  busy.value = true
  error.value = ''
  saved.value = ''
  try {
    const r = await action()
    if (r) fill(r)
    saved.value = message
  } catch (e) { error.value = e.message } finally { busy.value = false }
}
const save = () => {
  if (isNew.value) {
    const body = { category: category.value, visibility: form.value.visibility, tags: form.value.tags,
      questions: form.value.admin_questions, ...Object.fromEntries(TEXT.map((k) => [k, form.value[k]])) }
    if (form.value.code.trim()) body.code = form.value.code.trim()
    if (pricing.value) body.attrs = { pricing: pricingFen() }
    return act(() => admin.createEntity(body), '已新增')
  }
  return act(() => admin.saveEntity(original.value.entity_id, changes.value), '已保存，家长端立即生效')
}
const setActive = (active) => act(() => admin.setActive(original.value.entity_id, active), active ? '已上架' : '已下架')
const remove = () => act(async () => { await admin.deleteEntity(original.value.entity_id); emit('close') }, '已删除')
const addPricing = () => { pricing.value = { unitYuan: '', packages: [{ sessions: 12, totalYuan: '' }] } }
</script>

<template>
  <div class="absolute inset-0 z-20 flex justify-end bg-deck-950/50 backdrop-blur-[2px]" @click.self="emit('close')">
    <aside class="glass-panel flex h-full w-full max-w-xl flex-col !rounded-r-none p-4 text-xs">
      <header class="mb-3 flex items-start gap-2">
        <div class="min-w-0 flex-1">
          <p class="text-[11px] text-deck-500">{{ isNew ? '新增' : '编辑' }} · {{ CATEGORY_LABEL[category] }}
            <template v-if="original?.code"> · <span class="font-mono">{{ original.code }}</span></template>
            <template v-if="original?.origin"> · {{ ORIGIN_LABEL[original.origin] }}</template>
          </p>
          <p class="mt-0.5 truncate text-sm font-semibold text-deck-100">{{ form?.name || '（未命名）' }}</p>
        </div>
        <button class="text-deck-500 hover:text-deck-100" aria-label="关闭" @click="emit('close')">✕</button>
      </header>

      <div v-if="form" class="min-h-0 flex-1 space-y-3 overflow-y-auto pr-1">
        <label v-if="isNew" class="block space-y-1"><span class="text-deck-300">业务编号（可选，留空则不设）</span>
          <input v-model="form.code" maxlength="40" class="admin-input w-full font-mono" placeholder="如 F-INVOICE" />
        </label>
        <label v-for="k in TEXT" :key="k" class="block space-y-1"><span class="text-deck-300">{{ LABELS[k] }}</span>
          <textarea v-if="k === 'body' || k === 'pedagogy_highlight'" v-model="form[k]" :rows="k === 'body' ? 5 : 2" class="admin-input w-full resize-y" />
          <input v-else v-model="form[k]" class="admin-input w-full" :required="k === 'name'" />
        </label>
        <div class="space-y-1"><span class="text-deck-300">标签</span><TagInput v-model="form.tags" :max="10" :maxlength="20" /></div>
        <div class="space-y-1">
          <span class="text-deck-300">触发词 / 常见问法（灰色来自知识库文件，只读；青色是后台添加的）</span>
          <TagInput v-model="form.admin_questions" :readonly="original?.file_questions ?? []" />
        </div>
        <label class="flex items-center gap-2"><span class="text-deck-300">可见性</span>
          <select v-model="form.visibility" class="admin-input">
            <option value="public">家长端可检索</option><option value="internal">仅内部可见</option>
          </select>
        </label>

        <div v-if="category === 'course'" class="space-y-1.5 rounded-lg border border-deck-700/60 p-3">
          <p class="text-deck-300">价格（价格卡由这里计算；文字里不要写金额）</p>
          <PricingEditor v-if="pricing" v-model="pricing" />
          <p v-else-if="original?.attrs?.pricing?.private" class="text-deck-500">私教价格请在知识库文件中修改。</p>
          <button v-else type="button" class="text-[11px] text-signal-400 hover:underline" @click="addPricing">+ 设置价格</button>
        </div>
      </div>

      <footer class="mt-3 space-y-2 border-t border-deck-700/60 pt-3">
        <p v-if="willMarkEdited" class="rounded-lg bg-alert-400/10 px-3 py-1.5 text-alert-400">
          这条资料来自知识库文件。保存后将以后台为准，之后知识库文件的更新不会覆盖它的内容（触发词仍会合并）。
        </p>
        <p v-if="error" class="text-alert-400">{{ error }}</p>
        <p v-if="saved" class="text-signal-400">✓ {{ saved }}</p>
        <div class="flex flex-wrap items-center gap-2">
          <button class="admin-btn" :disabled="busy || !form?.name?.trim() || (!isNew && !Object.keys(changes).length)" @click="save">
            {{ busy ? '保存中…' : isNew ? '新增' : '保存' }}
          </button>
          <template v-if="!isNew && original">
            <button class="admin-btn !border-deck-700 !text-deck-300" :disabled="busy" @click="setActive(!original.is_active)">
              {{ original.is_active ? '下架' : '上架' }}
            </button>
            <template v-if="original.origin === 'admin_new'">
              <button v-if="!confirmDelete" class="admin-btn !border-alert-400/50 !text-alert-400" @click="confirmDelete = true">删除</button>
              <template v-else>
                <span class="text-alert-400">确定删除？</span>
                <button class="admin-btn !border-alert-400/50 !text-alert-400" :disabled="busy" @click="remove">确定</button>
                <button class="admin-btn !border-deck-700 !text-deck-300" @click="confirmDelete = false">取消</button>
              </template>
            </template>
            <span v-else class="text-[11px] text-deck-500">来自文件的资料只能下架，不能删除</span>
          </template>
        </div>
      </footer>
    </aside>
  </div>
</template>
