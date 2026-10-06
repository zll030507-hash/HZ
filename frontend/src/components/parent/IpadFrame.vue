<!-- 拟物 iPad 外框：银色金属边框（直线高光）、前置摄像头、悬浮投影与底部光晕、屏幕玻璃反光，固定 3:4 竖屏 -->
<template>
  <!-- container-type: size 让内部可以按容器的宽高（cqw / cqh）计算外框尺寸 -->
  <div class="flex h-full w-full items-center justify-center" style="container-type: size">
    <div class="relative aspect-[3/4] w-[min(100cqw,72cqh)] animate-float">
      <!-- 底部光晕：橙色系 -->
      <div class="absolute -bottom-6 left-[8%] right-[8%] h-12 rounded-[50%] bg-gradient-to-r from-ember-300/40 via-ember-400/40 to-ember-500/40 blur-2xl" />
      <div class="metal-bezel relative h-full w-full rounded-[2.6rem] p-[14px]">
        <!-- 直线高光只露在边框上：屏幕盖在它上面 -->
        <div class="metal-streaks absolute inset-0 rounded-[2.6rem]" />
        <span class="absolute left-1/2 top-[5px] z-10 h-[5px] w-[5px] -translate-x-1/2 rounded-full bg-[#1a1c20] ring-1 ring-black/30" />
        <div class="relative h-full w-full overflow-hidden rounded-[1.9rem] ring-1 ring-black/40">
          <slot />
          <!-- 屏幕玻璃斜向反光（炫光感），不响应鼠标 -->
          <div class="pointer-events-none absolute inset-0 bg-[linear-gradient(115deg,rgb(255_255_255/0.16)_0%,rgb(255_255_255/0.04)_22%,transparent_38%)]" />
        </div>
      </div>
    </div>
  </div>
</template>
