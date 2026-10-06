<!-- 30 秒极速攻单建议：流光边框 + 一句话判断 + 三步话术 + 演示用动作按钮 -->
<script setup>
import { onBeforeUnmount, ref } from 'vue'

defineProps({ playbook: { type: Object, required: true } })

const notice = ref('')
let timer
const demoAction = (name) => {
  notice.value = `演示环境：「${name}」不会实际发送`
  clearTimeout(timer)
  timer = setTimeout(() => { notice.value = '' }, 2200)
}
onBeforeUnmount(() => clearTimeout(timer))
</script>

<template>
  <div class="flow-border">
    <section class="rounded-[calc(0.9rem-1.5px)] bg-deck-900/95 p-4">
      <header class="mb-3 flex items-center justify-between gap-2">
        <h3 class="flex items-center gap-2 text-sm font-semibold text-alert-400">
          <svg viewBox="0 0 24 24" class="h-4 w-4 drop-shadow-[0_0_4px_rgb(245_184_61/0.9)]" fill="currentColor" aria-hidden="true">
            <path d="M12 2l2.4 6.9L21 9.3l-5.3 4.2L17.6 21 12 16.9 6.4 21l1.9-7.5L3 9.3l6.6-.4z" />
          </svg>
          30 秒极速攻单建议
        </h3>
        <span class="animate-breathe rounded-full border border-alert-400/50 bg-alert-400/10 px-2 py-0.5 font-mono text-[11px] text-alert-400">30s</span>
      </header>

      <p class="mb-3 rounded-lg bg-alert-400/[0.07] px-3 py-2 text-sm text-deck-100">
        <span class="mr-1 text-alert-400">判断</span>{{ playbook.verdict }}
      </p>

      <ol class="space-y-2">
        <li v-for="(s, i) in playbook.steps" :key="s.label" class="flex gap-3 text-[13px] leading-relaxed">
          <span class="flex h-5 w-5 shrink-0 items-center justify-center rounded-full border border-signal-400/50 font-mono text-[11px] text-signal-400">
            {{ i + 1 }}
          </span>
          <p class="text-deck-300"><span class="mr-1.5 font-medium text-deck-100">{{ s.label }}</span>{{ s.text }}</p>
        </li>
      </ol>

      <footer class="mt-4 flex flex-wrap items-center gap-2">
        <button
          class="rounded-full bg-gradient-to-r from-alert-400 to-neon-orange px-3.5 py-1.5 text-xs font-medium text-deck-950 shadow-[0_0_12px_rgb(245_184_61/0.5)] hover:brightness-110"
          @click="demoAction('发送体验课邀约')"
        >发送体验课邀约</button>
        <button
          class="rounded-full border border-deck-700 px-3.5 py-1.5 text-xs text-deck-300 hover:border-signal-400/50 hover:text-deck-100"
          @click="demoAction('标记已跟进')"
        >标记已跟进</button>
        <span class="text-[11px] text-signal-400 transition-opacity" :class="notice ? 'opacity-100' : 'opacity-0'">{{ notice || '　' }}</span>
        <span class="ml-auto text-[10px] text-deck-500">AI 生成内容，仅供参考</span>
      </footer>
    </section>
  </div>
</template>
