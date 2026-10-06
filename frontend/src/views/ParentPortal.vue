<!-- 家长端（Kiosk）。橙色炫光屏幕 + 黑蓝色文字与控件；在线时经后端对话并与驾驶舱联动，离线时按本地剧本兜底 -->
<script setup>
import { nextTick, onBeforeUnmount, onMounted, ref, watch, watchEffect } from 'vue'
import { useRoute } from 'vue-router'
import { useCatalogStore } from '@/stores/catalog'
import { useChatStore } from '@/stores/chat'
import { useConnStore } from '@/stores/conn'
import { createSocket } from '@/composables/useSocket'
import { resolveRoom } from '@/realtime/room'
import ChatMessage from '@/components/parent/ChatMessage.vue'
import TypingIndicator from '@/components/parent/TypingIndicator.vue'

const catalog = useCatalogStore()
const chat = useChatStore()
const conn = useConnStore()
const draft = ref('')
const flow = ref(null)

// 分屏页里与驾驶舱共用本页生成的房间；单独打开 /kiosk 时读取 ?room=
const room = resolveRoom(useRoute().query)
const socket = createSocket({
  role: 'parent',
  room,
  onMessage: (msg) => chat.onServer(msg),
  onOpen: () => chat.notifyStart(true),        // 连上（或重连）后恢复会话，不清空驾驶舱
})
chat.attach(socket)
watchEffect(() => { conn.parent = socket.state.status })

onMounted(() => { if (!chat.messages.length) chat.start() })
onBeforeUnmount(() => {
  socket.close()
  chat.attach(null)
  conn.parent = 'idle'
})

const send = () => {
  chat.sendText(draft.value)
  draft.value = ''
}

// 新消息、逐字打出、卡片出现时都滚到最底部
const last = () => chat.messages[chat.messages.length - 1]
watch(
  () => [chat.messages.length, last()?.text, last()?.card, chat.typing],
  async () => {
    await nextTick()
    flow.value?.scrollTo({ top: flow.value.scrollHeight, behavior: 'smooth' })
  },
)
</script>

<template>
  <div class="screen-ember relative flex h-full flex-col text-ink-900">
    <!-- 炫光：右上角的光斑 -->
    <div class="pointer-events-none absolute -right-10 top-16 h-40 w-40 rounded-full bg-ember-200/40 blur-3xl" />

    <!-- 顶部状态栏 -->
    <header class="relative flex items-center justify-between gap-3 border-b border-ink-900/15 bg-white/10 px-5 py-3 backdrop-blur-md">
      <div class="min-w-0">
        <p class="truncate text-sm font-semibold text-ink-900">{{ catalog.brand.shortName || catalog.brand.name }}<span class="ml-2 text-[10px] font-normal text-ink-800/70">由 {{ catalog.brand.poweredBy }} 提供</span></p>
        <p class="mt-0.5 flex items-center gap-2 text-xs text-ink-800/80">
          <span class="h-2 w-2 shrink-0 rounded-full bg-emerald-500 animate-breathe" />
          AI 首席咨询顾问小智已接入
        </p>
      </div>
      <button
        class="shrink-0 rounded-full border border-ink-900/30 bg-white/10 px-3 py-1.5 text-xs text-ink-900 hover:bg-white/20"
        @click="chat.start()"
      >重置场景</button>
    </header>

    <!-- 对话流 -->
    <main ref="flow" class="relative flex-1 space-y-4 overflow-y-auto px-5 py-6">
      <ChatMessage v-for="m in chat.messages" :key="m.id" :message="m" />
      <TypingIndicator v-if="chat.typing" />
    </main>

    <!-- 快捷气泡 + 输入栏 -->
    <footer class="relative border-t border-ink-900/15 bg-white/10 px-5 pb-4 pt-3 backdrop-blur-md">
      <div class="mb-3 flex min-h-[30px] flex-wrap gap-2">
        <button
          v-for="c in chat.chips" :key="c.label"
          :disabled="chat.busy"
          class="animate-msg-in rounded-full border border-ink-900/35 bg-white/15 px-3 py-1.5 text-xs font-medium text-ink-900 hover:bg-white/25 disabled:opacity-50"
          @click="chat.choose(c)"
        >{{ c.label }}</button>
      </div>
      <form class="flex items-center gap-2" @submit.prevent="send">
        <input
          v-model="draft"
          maxlength="200"
          placeholder="演示环境，请勿输入真实手机号"
          aria-label="输入消息"
          class="min-w-0 flex-1 rounded-full border border-ember-300/25 bg-ink-900/80 px-4 py-2 text-sm text-ember-100 placeholder:text-ember-200/60"
        />
        <button
          type="submit"
          :disabled="chat.busy || !draft.trim()"
          class="rounded-full border border-ember-300/40 bg-ink-900 px-4 py-2 text-sm font-medium text-ember-200 shadow-[0_0_12px_rgb(255_154_77/0.45)] disabled:opacity-60"
        >发送</button>
      </form>
      <p class="mt-2 text-center text-[11px] text-ink-900/70">AI 生成内容，仅供参考</p>
    </footer>
  </div>
</template>
