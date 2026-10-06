import { reactive } from 'vue'

// 应用通道客户端：地址按当前页面自动生成（https → wss），应用层心跳 20 秒、10 秒无回应判定断线，
// 断线后按 1/2/4/8/10 秒重连。这些参数来自 docs/ws-verification.md 的验证结论。
const HB_INTERVAL = 20000
const PONG_TIMEOUT = 10000
const BACKOFF = [1, 2, 4, 8, 10]
const FATAL = new Set(['too_many_connections', 'too_many_rooms'])   // 被拒绝时不再自动重连

export function createSocket({ role, room, onMessage, onOpen }) {
  const state = reactive({ status: 'connecting', error: null })   // connecting | open | reconnecting | rejected
  let ws = null
  let attempt = 0
  let hbTimer = null
  let pongTimer = null
  let retryTimer = null
  let stopped = false

  const url = () => {
    const proto = location.protocol === 'https:' ? 'wss:' : 'ws:'
    return `${proto}//${location.host}/ws/app?room=${room}&role=${role}`
  }

  const stopHeartbeat = () => { clearInterval(hbTimer); clearTimeout(pongTimer) }

  const drop = () => {
    stopHeartbeat()
    const old = ws
    ws = null
    try { old?.close() } catch {}
    if (stopped || state.status === 'rejected') return
    state.status = 'reconnecting'
    const wait = BACKOFF[Math.min(attempt, BACKOFF.length - 1)]
    attempt++
    retryTimer = setTimeout(connect, wait * 1000)
  }

  function connect() {
    clearTimeout(retryTimer)
    const s = new WebSocket(url())
    ws = s
    s.onopen = () => {
      if (s !== ws) return
      attempt = 0
      state.status = 'open'
      state.error = null
      hbTimer = setInterval(() => {
        if (s.readyState !== WebSocket.OPEN) return
        s.send(JSON.stringify({ type: 'ping', id: Date.now() }))
        pongTimer = setTimeout(() => { if (s === ws) drop() }, PONG_TIMEOUT)
      }, HB_INTERVAL)
      onOpen?.()
    }
    s.onmessage = (e) => {
      if (s !== ws) return
      let msg
      try { msg = JSON.parse(e.data) } catch { return }
      if (msg.type === 'pong') { clearTimeout(pongTimer); return }
      if (msg.type === 'error') {
        state.error = msg
        if (FATAL.has(msg.code)) state.status = 'rejected'
      }
      onMessage(msg)
    }
    s.onclose = () => { if (s === ws) drop() }
  }

  const send = (payload) => {
    if (!ws || ws.readyState !== WebSocket.OPEN) return false
    ws.send(JSON.stringify(payload))
    return true
  }

  const close = () => {
    stopped = true
    stopHeartbeat()
    clearTimeout(retryTimer)
    try { ws?.close() } catch {}
  }

  connect()
  return { state, send, close }
}
