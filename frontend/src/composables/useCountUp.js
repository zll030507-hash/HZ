import { onMounted, ref, watch } from 'vue'

// 数字滚动：挂载时从 0 滚动到目标值（只播放一次）；之后目标值变化时，从当前值平滑过渡到新值。
// 系统开启"减少动态效果"时直接显示结果。source 为返回目标值的函数
export function useCountUp(source, { duration = 1200, decimals = 0 } = {}) {
  const display = ref((0).toFixed(decimals))
  let current = 0
  let frame = 0

  const animateTo = (target, ms) => {
    cancelAnimationFrame(frame)
    if (window.matchMedia('(prefers-reduced-motion: reduce)').matches) {
      current = target
      display.value = target.toFixed(decimals)
      return
    }
    const from = current
    const start = performance.now()
    const tick = (now) => {
      const t = Math.min((now - start) / ms, 1)
      const eased = 1 - Math.pow(1 - t, 3)          // easeOutCubic：先快后慢
      current = from + (target - from) * eased
      display.value = current.toFixed(decimals)
      if (t < 1) frame = requestAnimationFrame(tick)
    }
    frame = requestAnimationFrame(tick)
  }

  onMounted(() => animateTo(source(), duration))
  watch(source, (v) => animateTo(v, 600))
  return display
}
