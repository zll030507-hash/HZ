<!-- 盲区补录：左边盲区列表（待处理 / 已解决），右边处理选中的一条。从"未命中预警"点"去补录"时自动选中那条 -->
<script setup>
import { computed, onMounted, ref, watch } from 'vue'
import { useAdminStore } from '@/stores/admin'
import GapActions from './GapActions.vue'

const admin = useAdminStore()
// 选中的盲区单独保存：处理完后它会从"待处理"列表里消失，但右边要继续显示处理结果和"可能也已解决"的提示
const selected = ref(null)
const selectedId = computed(() => selected.value?.id ?? null)
const error = ref('')

const load = async () => {
  error.value = ''
  try {
    await admin.loadGaps()
    if (admin.focusQuery) {
      selected.value = admin.gaps.find((g) => g.query === admin.focusQuery) ?? selected.value
      admin.focusQuery = null
    }
    if (!selected.value && admin.gapStatus === 'open') selected.value = admin.gaps[0] ?? null
  } catch (e) { error.value = e.message }
}
onMounted(load)
watch(() => admin.gapStatus, () => { selected.value = null; load() })
watch(() => admin.focusQuery, (q) => { if (q) load() })

const reopen = async (g) => {
  try { await admin.reopenGap(g.id) } catch (e) { error.value = e.message }
}
const time = (t) => t.replace('T', ' ').slice(5, 16)
</script>

<template>
  <div class="grid h-full min-h-0 grid-cols-[minmax(0,2fr)_minmax(0,3fr)] gap-3">
    <section class="glass-panel flex min-h-0 flex-col p-3">
      <div class="mb-2 flex items-center gap-1.5 text-xs">
        <button v-for="[k, label] in [['open', '待处理'], ['resolved', '已解决']]" :key="k"
                class="rounded-full border px-2.5 py-0.5 transition"
                :class="admin.gapStatus === k ? 'border-signal-400/60 text-signal-400' : 'border-deck-700 text-deck-500 hover:text-deck-300'"
                @click="admin.gapStatus = k">{{ label }}</button>
        <span class="ml-auto font-mono text-[10px] text-deck-500">共 {{ admin.gapTotal }} 条</span>
        <button class="text-[11px] text-deck-500 hover:text-signal-400" title="刷新" @click="load">↻</button>
      </div>
      <p v-if="error" class="mb-2 text-xs text-alert-400">{{ error }}</p>
      <p v-if="!admin.gaps.length" class="py-6 text-center text-xs text-deck-500">
        {{ admin.gapStatus === 'open' ? '没有待处理的盲区 🎉' : '还没有已解决的盲区' }}
      </p>
      <ul class="min-h-0 flex-1 space-y-1.5 overflow-y-auto pr-1">
        <li v-for="g in admin.gaps" :key="g.id">
          <button v-if="admin.gapStatus === 'open'"
                  class="flex w-full items-center gap-2 rounded-lg px-2.5 py-2 text-left text-xs transition"
                  :class="g.id === selectedId ? 'bg-neon-orange/15 ring-1 ring-neon-orange/40' : 'bg-deck-800/50 hover:bg-deck-800'"
                  @click="selected = g">
            <span class="min-w-0 flex-1 truncate text-deck-100">{{ g.query }}</span>
            <span class="shrink-0 font-mono text-[11px] text-alert-400">{{ g.count }} 次</span>
          </button>
          <div v-else class="flex items-center gap-2 rounded-lg bg-deck-800/40 px-2.5 py-2 text-xs">
            <span class="min-w-0 flex-1 truncate text-deck-300">{{ g.query }}</span>
            <span class="shrink-0 font-mono text-[10px] text-deck-500">{{ time(g.last_seen) }}</span>
            <button class="shrink-0 text-[11px] text-signal-400 hover:underline" @click="reopen(g)">重新打开</button>
          </div>
        </li>
      </ul>
    </section>

    <section class="glass-panel min-h-0 p-4">
      <GapActions v-if="selected" :gap="selected" />
      <p v-else class="py-10 text-center text-xs text-deck-500">
        {{ admin.gapStatus === 'open' ? '在左边选一条盲区开始处理' : '已解决的盲区可以重新打开后再处理' }}
      </p>
    </section>
  </div>
</template>
