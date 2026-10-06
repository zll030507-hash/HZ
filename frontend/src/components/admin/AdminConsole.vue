<!-- 知识库管理后台：输入管理密钥 → 盲区补录 / 资料管理 / 资料导入。嵌在演示页、驾驶舱的右侧（closable 时显示"返回驾驶舱"），
     也可以在 /admin 单独全屏使用。密钥只放在当前标签页，关闭即清除 -->
<script setup>
import { ref } from 'vue'
import { useAdminStore } from '@/stores/admin'
import GapPanel from './GapPanel.vue'
import EntityTable from './EntityTable.vue'
import UploadPanel from './UploadPanel.vue'

defineProps({ closable: { type: Boolean, default: false } })
const emit = defineEmits(['close'])
const admin = useAdminStore()
const keyInput = ref('')
const loginError = ref('')
const busy = ref(false)

const login = async () => {
  busy.value = true
  loginError.value = await admin.login(keyInput.value)
  busy.value = false
  if (!loginError.value) keyInput.value = ''
}
</script>

<template>
  <div class="dot-grid relative flex h-full min-h-0 flex-col p-4 text-deck-100">
    <header class="mb-3 flex items-center gap-3">
      <h2 class="text-sm font-semibold">知识库管理</h2>
      <span class="font-mono text-[10px] uppercase tracking-[0.2em] text-deck-500">Knowledge Admin</span>
      <nav v-if="admin.authed" class="ml-3 flex gap-1.5 text-xs">
        <button v-for="[k, label] in [['gaps', '盲区补录'], ['entities', '资料管理'], ['uploads', '资料导入']]" :key="k"
                class="flex items-center gap-1.5 rounded-full border px-3 py-1 transition"
                :class="admin.tab === k ? 'border-signal-400/60 bg-signal-400/10 text-signal-400' : 'border-deck-700 text-deck-300 hover:text-deck-100'"
                @click="admin.tab = k">
          {{ label }}
          <span v-if="k === 'gaps' && admin.openGapTotal" class="rounded-full bg-neon-orange/20 px-1.5 font-mono text-[10px] text-neon-orange">{{ admin.openGapTotal }}</span>
        </button>
      </nav>
      <span class="ml-auto flex items-center gap-2 text-xs">
        <button v-if="admin.authed" class="text-deck-500 hover:text-deck-300" title="清除这个标签页里的管理密钥" @click="admin.logout()">退出</button>
        <button v-if="closable" class="admin-btn" @click="emit('close')">返回驾驶舱</button>
      </span>
    </header>

    <!-- 输入管理密钥 -->
    <form v-if="!admin.authed" class="glass-panel mx-auto mt-12 w-full max-w-sm space-y-3 p-5 text-xs" @submit.prevent="login">
      <p class="text-sm font-semibold">输入管理密钥</p>
      <p class="text-deck-500">密钥只保存在当前标签页，关闭页面后需要重新输入。</p>
      <input v-model="keyInput" type="password" autocomplete="off" class="admin-input w-full" placeholder="管理密钥" required />
      <p v-if="loginError" class="text-alert-400">{{ loginError }}</p>
      <button class="admin-btn w-full" :disabled="busy || !keyInput">{{ busy ? '验证中…' : '进入' }}</button>
    </form>

    <div v-else class="min-h-0 flex-1">
      <GapPanel v-if="admin.tab === 'gaps'" />
      <EntityTable v-else-if="admin.tab === 'entities'" />
      <UploadPanel v-else />
    </div>
  </div>
</template>
