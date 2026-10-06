<!-- 资料管理列表：按类别、在售状态、来源筛选，关键词搜索，分页；点一行打开编辑抽屉 -->
<script setup>
import { computed, onMounted, ref } from 'vue'
import { CATEGORY_LABEL, ORIGIN_LABEL, useAdminStore } from '@/stores/admin'
import EntityEditor from './EntityEditor.vue'

const admin = useAdminStore()
const error = ref('')
const editing = ref(null)        // { id } 编辑已有 / { category } 新增
const newCategory = ref('faq')
const pages = computed(() => Math.max(1, Math.ceil(admin.entityTotal / admin.pageSize)))

const load = async () => {
  error.value = ''
  try { await admin.loadEntities() } catch (e) { error.value = e.message }
}
const search = () => { admin.page = 0; load() }
const go = (delta) => { admin.page = Math.min(pages.value - 1, Math.max(0, admin.page + delta)); load() }
const toggle = async (e) => {
  try { await admin.setActive(e.entity_id, !e.is_active) } catch (err) { error.value = err.message }
}
onMounted(() => {
  load()
  if (admin.focusEntityId) {                 // 从盲区补录"去资料管理修改答案"跳过来
    editing.value = { id: admin.focusEntityId }
    admin.focusEntityId = null
  }
})

const ORIGIN_STYLE = {
  file: 'bg-deck-700/60 text-deck-300', admin_edited: 'bg-alert-400/15 text-alert-400', admin_new: 'bg-neon-violet/15 text-neon-violet',
}
</script>

<template>
  <div class="relative flex h-full min-h-0 flex-col gap-3">
    <form class="glass-panel flex flex-wrap items-center gap-2 p-3 text-xs" @submit.prevent="search">
      <select v-model="admin.filters.category" class="admin-input" @change="search">
        <option value="">全部类别</option>
        <option v-for="(label, k) in CATEGORY_LABEL" :key="k" :value="k">{{ label }}</option>
      </select>
      <select v-model="admin.filters.is_active" class="admin-input" @change="search">
        <option value="">全部状态</option><option value="true">在售</option><option value="false">已下架</option>
      </select>
      <select v-model="admin.filters.origin" class="admin-input" @change="search">
        <option value="">全部来源</option>
        <option v-for="(label, k) in ORIGIN_LABEL" :key="k" :value="k">{{ label }}</option>
      </select>
      <input v-model="admin.filters.q" maxlength="50" class="admin-input min-w-32 flex-1" placeholder="搜索名称、编号、正文" />
      <button class="admin-btn">搜索</button>
      <span class="ml-auto flex items-center gap-1.5">
        <select v-model="newCategory" class="admin-input">
          <option v-for="(label, k) in CATEGORY_LABEL" :key="k" :value="k">{{ label }}</option>
        </select>
        <button type="button" class="admin-btn" @click="editing = { category: newCategory }">+ 新增资料</button>
      </span>
    </form>

    <p v-if="error" class="text-xs text-alert-400">{{ error }}</p>

    <div class="glass-panel min-h-0 flex-1 overflow-y-auto">
      <table class="w-full text-left text-xs">
        <thead class="sticky top-0 bg-deck-900/95 text-[11px] text-deck-500">
          <tr><th class="px-3 py-2 font-normal">编号</th><th class="px-3 py-2 font-normal">名称</th><th class="px-3 py-2 font-normal">类别</th>
            <th class="px-3 py-2 font-normal">来源</th><th class="px-3 py-2 font-normal">在售</th></tr>
        </thead>
        <tbody>
          <tr v-for="e in admin.entities" :key="e.entity_id" class="cursor-pointer border-t border-deck-700/40 hover:bg-deck-800/60"
              @click="editing = { id: e.entity_id }">
            <td class="px-3 py-2 font-mono text-[11px] text-deck-500">{{ e.code || '—' }}</td>
            <td class="max-w-0 truncate px-3 py-2 text-deck-100" :class="!e.is_active && 'text-deck-500 line-through'">{{ e.name }}</td>
            <td class="px-3 py-2 text-deck-300">{{ CATEGORY_LABEL[e.category] }}<span v-if="e.visibility === 'internal'" class="ml-1 text-[10px] text-alert-400">内部</span></td>
            <td class="px-3 py-2"><span class="rounded-full px-2 py-0.5 text-[10px]" :class="ORIGIN_STYLE[e.origin]">{{ ORIGIN_LABEL[e.origin] }}</span></td>
            <td class="px-3 py-2" @click.stop>
              <button class="relative h-4 w-7 rounded-full transition" :class="e.is_active ? 'bg-signal-400/40' : 'bg-deck-700'"
                      :title="e.is_active ? '点击下架' : '点击上架'" @click="toggle(e)">
                <span class="absolute top-0.5 h-3 w-3 rounded-full transition-all" :class="e.is_active ? 'left-3.5 bg-signal-400' : 'left-0.5 bg-deck-500'" />
              </button>
            </td>
          </tr>
          <tr v-if="!admin.entities.length"><td colspan="5" class="px-3 py-8 text-center text-deck-500">没有符合条件的资料</td></tr>
        </tbody>
      </table>
    </div>

    <div class="flex items-center justify-end gap-2 text-xs text-deck-500">
      <span>共 {{ admin.entityTotal }} 条 · 第 {{ admin.page + 1 }} / {{ pages }} 页</span>
      <button class="admin-btn" :disabled="admin.page === 0" @click="go(-1)">上一页</button>
      <button class="admin-btn" :disabled="admin.page >= pages - 1" @click="go(1)">下一页</button>
    </div>

    <EntityEditor v-if="editing" :target="editing" @close="editing = null" />
  </div>
</template>
