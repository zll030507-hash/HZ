<!-- 资料导入：拖放或选择文件上传（阶段 4），解析成资料草稿并审核（阶段 5，会产生模型费用：先显示预计用量，确认后才开始）。
     后端核对类型和文件头、限制大小和总量，前端只做提前提示 -->
<script setup>
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { useAdminStore } from '@/stores/admin'
import UploadResult from './UploadResult.vue'

const admin = useAdminStore()
const items = ref([])
const usage = ref(null)
const results = ref([])
const error = ref('')
const busy = ref(false)
const dragging = ref(false)
const picker = ref(null)
const confirmId = ref(null)
const estimate = ref(null)      // { file_id, ...预计用量 }：等待确认解析
const viewing = ref(null)       // 正在查看解析结果的文件
let timer = null

const KIND_LABEL = { pdf: 'PDF', pptx: 'PPT', image: '图片' }
const STATUS = {
  pending: ['待解析', 'bg-deck-700/60 text-deck-300'], parsed: ['已解析', 'bg-signal-400/15 text-signal-400'],
  failed: ['解析失败', 'bg-alert-400/15 text-alert-400'], imported: ['已入库', 'bg-neon-violet/15 text-neon-violet'],
  discarded: ['已放弃', 'bg-deck-800 text-deck-500'],
}
const mb = (n) => {                       // 不到 1 MB 按 KB 显示；整数不带小数
  const [v, unit] = n < 1024 * 1024 ? [n / 1024, 'KB'] : [n / 1024 / 1024, 'MB']
  return `${Number.isInteger(v) ? v : Math.max(v, 0.1).toFixed(1)} ${unit}`
}
const limits = computed(() => usage.value
  ? `单个不超过 ${mb(usage.value.maxFile)}，一次最多 ${usage.value.maxFiles} 个；已用 ${mb(usage.value.used)} / ${mb(usage.value.limit)}`
  : '')

const load = async () => {
  error.value = ''
  try {
    const r = await admin.listUploads()
    items.value = r.items
    usage.value = r.usage
  } catch (e) { error.value = e.message }
  clearTimeout(timer)
  if (items.value.some((f) => f.parsing)) timer = setTimeout(load, 2000)   // 有文件在解析：每 2 秒刷新
}
onMounted(load)
onBeforeUnmount(() => clearTimeout(timer))

const askParse = async (f) => {
  error.value = ''
  try { estimate.value = { file_id: f.file_id, name: f.original_name, ...(await admin.estimateParse(f.file_id)) } } catch (e) { error.value = e.message }
}
const confirmParse = async () => {
  const id = estimate.value.file_id
  estimate.value = null
  try { await admin.startParse(id) } catch (e) { error.value = e.message }
  await load()
}

const send = async (fileList) => {
  const files = [...fileList]
  if (!files.length || busy.value) return
  busy.value = true
  error.value = ''
  results.value = []
  try {
    const r = await admin.uploadFiles(files)
    results.value = r.results
    await load()
  } catch (e) { error.value = e.message } finally {
    busy.value = false
    if (picker.value) picker.value.value = ''
  }
}
const onDrop = (e) => { dragging.value = false; send(e.dataTransfer.files) }
const remove = async (id) => {
  confirmId.value = null
  try { await admin.deleteUpload(id); await load() } catch (e) { error.value = e.message }
}
</script>

<template>
  <div class="relative flex h-full min-h-0 flex-col gap-3 text-xs">
    <p class="rounded-lg border border-neon-orange/30 bg-neon-orange/[0.06] px-3 py-1.5 text-neon-orange">
      演示环境，请勿上传含真实个人信息的文件（家长、孩子、老师的姓名、电话、照片等）。
    </p>

    <!-- 拖放区 -->
    <div class="glass-panel flex cursor-pointer flex-col items-center gap-1.5 border-dashed px-4 py-6 text-center transition"
         :class="dragging ? '!border-signal-400/70 bg-signal-400/10' : ''"
         @click="picker?.click()" @dragover.prevent="dragging = true" @dragleave.prevent="dragging = false" @drop.prevent="onDrop">
      <p class="text-sm text-deck-100">{{ busy ? '上传中…' : '把文件拖到这里，或点击选择' }}</p>
      <p class="text-deck-500">支持 PDF、PPTX、PNG、JPG（旧版 .ppt 请先另存为 .pptx）</p>
      <p v-if="limits" class="text-deck-500">{{ limits }}</p>
      <input ref="picker" type="file" multiple class="hidden" accept=".pdf,.pptx,.png,.jpg,.jpeg" @change="send($event.target.files)" />
    </div>

    <!-- 本次上传结果 -->
    <ul v-if="results.length" class="space-y-1">
      <li v-for="(r, i) in results" :key="i" class="flex items-center gap-2 rounded-lg bg-deck-800/60 px-3 py-1.5">
        <span :class="r.ok ? 'text-signal-400' : 'text-alert-400'">{{ r.ok ? '✓' : '✕' }}</span>
        <span class="min-w-0 flex-1 truncate text-deck-100">{{ r.name }}</span>
        <span :class="r.ok ? 'text-signal-400' : 'text-alert-400'">{{ r.ok ? '已上传，待解析' : r.error }}</span>
      </li>
    </ul>
    <p v-if="error" class="text-alert-400">{{ error }}</p>

    <!-- 已上传文件 -->
    <div class="glass-panel min-h-0 flex-1 overflow-y-auto p-3">
      <div class="mb-2 flex items-center justify-between text-deck-500">
        <span>已上传文件（解析后点文件名，逐条审核草稿并入库）</span>
        <button class="hover:text-deck-300" title="刷新" @click="load">共 {{ items.length }} 个 ↻</button>
      </div>
      <!-- 确认解析：先看预计用量 -->
      <div v-if="estimate" class="mb-3 space-y-1.5 rounded-lg border border-signal-400/40 bg-signal-400/[0.06] px-3 py-2.5">
        <p class="text-deck-100">解析「{{ estimate.name }}」</p>
        <template v-if="estimate.ok">
          <p class="text-deck-300">预计调用模型 {{ estimate.calls }} 次，约 {{ estimate.tokens.toLocaleString() }} token（会产生费用）；
            今日可用于解析的额度还剩约 {{ estimate.remaining.toLocaleString() }} token。</p>
          <p v-if="estimate.truncated" class="text-neon-orange">文件较长，只提取前面一部分（每个文件最多 {{ estimate.calls }} 次调用）。</p>
          <span class="flex gap-2">
            <button class="admin-btn" @click="confirmParse">确认解析</button>
            <button class="admin-btn !border-deck-700 !text-deck-300" @click="estimate = null">取消</button>
          </span>
        </template>
        <template v-else>
          <p class="text-alert-400">不能解析：{{ estimate.reason }}</p>
          <button class="admin-btn !border-deck-700 !text-deck-300" @click="estimate.unreadable ? confirmParse() : (estimate = null)">{{ estimate.unreadable ? '标为解析失败' : '知道了' }}</button>
        </template>
      </div>
      <p v-if="!items.length" class="py-6 text-center text-deck-500">还没有上传文件</p>
      <table v-else class="w-full table-fixed">
        <thead class="text-left text-[11px] text-deck-500">
          <tr><th class="pb-1.5 font-normal">文件名</th><th class="w-14 font-normal">类型</th><th class="w-20 font-normal">大小</th>
            <th class="w-20 font-normal">状态</th><th class="w-36 font-normal">上传时间</th><th class="w-32" /></tr>
        </thead>
        <tbody>
          <tr v-for="f in items" :key="f.file_id" class="border-t border-deck-800">
            <td class="truncate py-1.5 pr-2" :title="f.original_name">
              <button v-if="['parsed', 'imported', 'discarded'].includes(f.status)" class="text-signal-400 hover:underline" @click="viewing = f">{{ f.original_name }}</button>
              <span v-else class="text-deck-100">{{ f.original_name }}</span>
              <span v-if="f.status === 'parsed'" class="ml-1.5 text-[10px] text-neon-orange">{{ f.drafts }} 条待审核</span>
              <p v-if="f.error" class="truncate text-[10px]" :class="f.status === 'failed' ? 'text-alert-400' : 'text-deck-500'" :title="f.error">{{ f.error }}</p>
            </td>
            <td class="text-deck-300">{{ KIND_LABEL[f.kind] }}</td>
            <td class="font-mono text-deck-300">{{ mb(f.size) }}</td>
            <td>
              <span v-if="f.parsing" class="rounded bg-signal-400/15 px-1.5 py-0.5 text-[10px] text-signal-400">解析中…</span>
              <span v-else class="rounded px-1.5 py-0.5 text-[10px]" :class="STATUS[f.status][1]">{{ STATUS[f.status][0] }}</span>
            </td>
            <td class="font-mono text-[11px] text-deck-500">{{ f.created_at.replace('T', ' ') }}</td>
            <td class="space-x-2 text-right">
              <button v-if="!f.parsing && ['pending', 'failed', 'parsed'].includes(f.status) && confirmId !== f.file_id"
                      class="text-signal-400 hover:underline" @click="askParse(f)">{{ f.status === 'pending' ? '解析' : '重新解析' }}</button>
              <button v-if="!f.parsing && confirmId !== f.file_id" class="text-deck-500 hover:text-alert-400" @click="confirmId = f.file_id">删除</button>
              <span v-else class="space-x-2">
                <button class="text-alert-400" @click="remove(f.file_id)">确定</button>
                <button class="text-deck-500" @click="confirmId = null">取消</button>
              </span>
            </td>
          </tr>
        </tbody>
      </table>
    </div>
    <UploadResult v-if="viewing" :file="viewing" @close="viewing = null; load()" />
  </div>
</template>
