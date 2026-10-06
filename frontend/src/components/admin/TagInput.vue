<!-- 标签输入：回车或逗号添加，× 删除；readonly 的标签（如来自文件的触发词）只显示不可删 -->
<script setup>
import { ref } from 'vue'

const model = defineModel({ type: Array, default: () => [] })
const props = defineProps({
  readonly: { type: Array, default: () => [] },
  placeholder: { type: String, default: '输入后按回车添加' },
  max: { type: Number, default: 20 },
  maxlength: { type: Number, default: 50 },
})
const draft = ref('')

const add = () => {
  const items = draft.value.split(/[,，、]/).map((s) => s.trim()).filter(Boolean)
  const next = [...model.value]
  for (const item of items) {
    if (!next.includes(item) && !props.readonly.includes(item) && next.length + props.readonly.length < props.max) next.push(item)
  }
  model.value = next
  draft.value = ''
}
const remove = (item) => { model.value = model.value.filter((x) => x !== item) }
</script>

<template>
  <div class="flex flex-wrap items-center gap-1.5 rounded-lg border border-deck-700 bg-deck-950/60 p-1.5">
    <span v-for="t in readonly" :key="`r-${t}`" class="rounded-full bg-deck-700/60 px-2 py-0.5 text-[11px] text-deck-300" title="来自知识库文件，在这里不能修改">
      {{ t }}
    </span>
    <span v-for="t in model" :key="t" class="flex items-center gap-1 rounded-full bg-signal-400/15 px-2 py-0.5 text-[11px] text-signal-400">
      {{ t }}
      <button type="button" class="text-signal-400/70 hover:text-signal-400" :aria-label="`删除 ${t}`" @click="remove(t)">×</button>
    </span>
    <input
      v-model="draft" :maxlength="maxlength" :placeholder="placeholder"
      class="min-w-24 flex-1 bg-transparent px-1 py-0.5 text-xs text-deck-100 outline-none placeholder:text-deck-500"
      @keydown.enter.prevent="add" @keydown="(e) => (e.key === ',' || e.key === '，') && (e.preventDefault(), add())" @blur="add"
    />
  </div>
</template>
