<!-- 小智正在输入：头像 + 三个跳动的点 -->
<template>
  <div class="flex animate-msg-in items-end gap-3">
    <span class="flex h-9 w-9 shrink-0 items-center justify-center rounded-full bg-gradient-to-br from-ember-200 to-ember-500 text-sm font-semibold text-ink-900 shadow-[0_0_14px_rgb(255_154_77/0.6)] ring-2 ring-ink-900">智</span>
    <span class="flex items-center gap-1.5 rounded-2xl rounded-tl-sm border border-ember-300/25 bg-ink-900/85 px-4 py-3" aria-label="小智正在输入">
      <span v-for="i in 3" :key="i" class="h-1.5 w-1.5 rounded-full bg-ember-300 animate-typing" :style="{ animationDelay: `${i * 0.15}s` }" />
    </span>
  </div>
</template>
