<!-- 课程价格编辑：以"元"输入，保存时由父组件换算成"分"（后端只接受以分为单位的正整数）；折合每节实时显示 -->
<script setup>
import { computed } from 'vue'
import { formatYuan } from '@/utils/pricing'

// model：{ unitYuan, packages: [{ sessions, totalYuan }] }
const model = defineModel({ type: Object, required: true })

const perSession = (p) => {
  const fen = Math.round(Number(p.totalYuan) * 100)
  return p.sessions > 0 && fen > 0 ? formatYuan(Math.round(fen / p.sessions)) : '—'
}
const addPackage = () => model.value.packages.push({ sessions: 12, totalYuan: '' })
const removePackage = (i) => model.value.packages.splice(i, 1)
const unitFen = computed(() => Math.round(Number(model.value.unitYuan) * 100))
</script>

<template>
  <div class="space-y-2">
    <label class="flex items-center gap-2 text-xs">
      <span class="w-16 shrink-0 text-deck-300">单次价</span>
      <input v-model="model.unitYuan" type="number" min="0" step="0.01" class="admin-input w-28" />
      <span class="text-deck-500">元</span>
      <span v-if="unitFen > 0" class="font-mono text-[11px] text-deck-500">= {{ unitFen }} 分</span>
    </label>
    <div v-for="(p, i) in model.packages" :key="i" class="flex items-center gap-2 text-xs">
      <span class="w-16 shrink-0 text-deck-300">课包 {{ i + 1 }}</span>
      <input v-model.number="p.sessions" type="number" min="1" step="1" class="admin-input w-16" />
      <span class="text-deck-500">次，共</span>
      <input v-model="p.totalYuan" type="number" min="0" step="0.01" class="admin-input w-28" />
      <span class="text-deck-500">元</span>
      <span class="font-mono text-[11px] text-deck-500">折合每节 {{ perSession(p) }}</span>
      <button type="button" class="ml-auto text-[11px] text-deck-500 hover:text-alert-400" @click="removePackage(i)">删除</button>
    </div>
    <button type="button" class="text-[11px] text-signal-400 hover:underline" @click="addPackage">+ 添加课包</button>
  </div>
</template>
