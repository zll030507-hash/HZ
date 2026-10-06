<!-- 原地留资：手机号 + 时间偏好（具体时段由顾问按实时排课确认）。号码只在页面内存中使用，不保存、不发送；提供一键示例号码 -->
<script setup>
import { computed, ref } from 'vue'
import { useCatalogStore } from '@/stores/catalog'
import { useChatStore } from '@/stores/chat'

const DEMO_PHONE = '13800000000'
const chat = useChatStore()
const catalog = useCatalogStore()
const phone = ref('')
const slot = ref(catalog.timePreferences[0])
const error = ref('')
const submitted = computed(() => chat.ctx.phone !== null)

const submit = () => {
  const digits = phone.value.replace(/\D/g, '')
  if (!/^1\d{10}$/.test(digits)) {
    error.value = '请输入 11 位手机号，或点击"使用示例号码"'
    return
  }
  error.value = ''
  chat.submitLead({ phone: digits, slot: slot.value })
}
</script>

<template>
  <form class="kiosk-card space-y-3 p-4" @submit.prevent="submit">
    <p class="rounded-lg bg-ember-500/15 px-3 py-1.5 text-[11px] text-ember-200">⚠ 演示环境，请勿输入真实手机号</p>

    <div class="flex gap-2">
      <input
        v-model="phone"
        :disabled="submitted"
        inputmode="numeric"
        maxlength="13"
        placeholder="手机号"
        aria-label="手机号"
        class="min-w-0 flex-1 rounded-lg border border-ember-300/25 bg-ink-800 px-3 py-2 font-mono text-sm text-ember-100 placeholder:text-ember-200/40 disabled:opacity-60"
      />
      <button
        type="button"
        :disabled="submitted"
        class="shrink-0 rounded-lg border border-ember-300/40 px-3 text-xs text-ember-200 hover:bg-ember-300/10 disabled:opacity-50"
        @click="phone = DEMO_PHONE"
      >使用示例号码</button>
    </div>

    <div>
      <p class="mb-1.5 text-xs text-ember-200/80">方便的时间（具体时段由顾问确认）</p>
      <div class="grid grid-cols-2 gap-2">
        <button
          v-for="s in catalog.timePreferences" :key="s" type="button" :disabled="submitted"
          class="rounded-lg border px-3 py-1.5 text-xs transition"
          :class="slot === s
            ? 'border-ember-300 bg-ember-300/20 text-ember-100 shadow-[0_0_10px_rgb(255_154_77/0.4)]'
            : 'border-ember-300/20 text-ember-200/70 hover:border-ember-300/50'"
          @click="slot = s"
        >{{ s }}</button>
      </div>
    </div>

    <p v-if="error" class="text-xs text-ember-300">{{ error }}</p>

    <button
      type="submit"
      :disabled="submitted || chat.busy"
      class="w-full rounded-full bg-gradient-to-r from-ember-300 to-ember-500 py-2 text-sm font-semibold text-ink-900 shadow-[0_0_14px_rgb(255_154_77/0.6)] hover:brightness-110 disabled:opacity-50"
    >{{ submitted ? '已提交' : '锁定 9.9 元体验课' }}</button>
  </form>
</template>
