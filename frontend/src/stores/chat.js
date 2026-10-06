import { defineStore } from 'pinia'
import script from '@demo/chat-script.json'
import { useConnStore } from './conn'

const TYPING_DELAY = 800      // 本地兜底时，AI 回复前"正在输入"的时长（毫秒）；在线时由后端控制
const CHAR_INTERVAL = 30      // 逐字打出的间隔（毫秒）
const REPLY_TIMEOUT = 5000    // 在线发出后 5 秒内没有回复，改用本地剧本兜底
const sleep = (ms) => new Promise((r) => setTimeout(r, ms))
const reducedMotion = () => window.matchMedia('(prefers-reduced-motion: reduce)').matches

export const maskPhone = (phone) => phone.replace(/^(\d{3})\d{4}(\d{4})$/, '$1****$2')

// 离线兜底的关键词匹配：涉及医疗诊断的一律走医疗模板（不暗示疗效），与后端 engine.match_text 一致
const matchText = (text) =>
  script.medicalWords.some((w) => text.includes(w))
    ? 'medical'
    : script.keywords.find((k) => k.words.some((w) => text.includes(w)))?.next ?? 'fallback'

let msgId = 0
let run = 0                   // 每次重置 +1，用来中止进行中的打字效果
let socket = null             // 由 ParentPortal 注入；为空或未连接时走本地剧本
let pending = null            // 等待后端回复的这一轮：{ node, timer }

// 家长端对话：在线时由后端（docs/ws-protocol.md）驱动，离线时按 data/demo/chat-script.json 本地兜底
export const useChatStore = defineStore('chat', {
  state: () => ({
    messages: [],             // { id, role: 'advisor' | 'parent' | 'system', text, card, source（知识库出处）, done }
    chips: [],
    lastChips: [],            // 兜底回复后恢复的上一组快捷气泡
    typing: false,
    busy: false,
    ctx: { age: null, phone: null, slot: null },   // 完整手机号只保存在页面内存中，只向后端发送打码后的号码
  }),
  actions: {
    attach(s) {
      socket = s
    },

    // 开始 / 重置：本地立即显示欢迎语；在线时通知后端开始新会话（后端只记录欢迎语，不重复发送）
    start() {
      run++
      this.cancelPending()
      this.$reset()
      const node = script.nodes[script.start]
      this.messages.push({ id: ++msgId, role: 'advisor', text: node.reply, card: null, done: true })
      this.chips = node.chips
      this.lastChips = node.chips
      this.notifyStart()
    },

    // resume：断线重连时保留后端已有的会话；重置场景时不带 resume，后端新建会话并清空驾驶舱上的这条线索
    notifyStart(resume = false) {
      const conn = useConnStore()
      if (socket?.send({ type: 'parent.start', silent: true, resume })) conn.offline = false
    },

    choose(chip) {
      if (this.busy) return
      if (chip.action === 'reset') return this.start()
      this.say(chip.label)
      Object.assign(this.ctx, chip.set ?? {})
      this.ask({ type: 'parent.chip', label: chip.label }, chip.next)
    },

    sendText(raw) {
      const text = raw.trim().slice(0, 200)
      if (!text || this.busy) return
      this.say(text)
      this.ask({ type: 'parent.text', text }, matchText(text))   // 匹配不到关键词：兜底回复，转人工顾问
    },

    submitLead({ phone, slot }) {
      if (this.busy) return
      this.ctx.phone = phone
      this.ctx.slot = slot
      const masked = maskPhone(phone)
      this.say(`已提交：${masked} · ${slot}`)
      this.ask({ type: 'parent.lead', phoneMasked: masked, slot }, 'booked')
    },

    say(text) {
      this.messages.push({ id: ++msgId, role: 'parent', text, card: null, done: true })
    },

    // 在线：发给后端并等待回复，超时则本地兜底；离线：直接走本地剧本
    ask(payload, localNode) {
      this.busy = true
      this.chips = []
      const conn = useConnStore()
      if (!socket?.send(payload)) {
        conn.offline = true
        return this.replyLocal(localNode)
      }
      const token = run
      pending = {
        node: localNode,
        timer: setTimeout(() => {
          if (token !== run || !pending) return
          pending = null
          conn.offline = true
          this.replyLocal(localNode)
        }, REPLY_TIMEOUT),
      }
    },

    cancelPending() {
      if (pending) clearTimeout(pending.timer)
      pending = null
    },

    // 处理后端推送给家长端的消息
    onServer(msg) {
      if (msg.type === 'advisor.typing') {
        if (pending) this.typing = true
      } else if (msg.type === 'advisor.reply') {
        if (!pending) return                       // 已经本地兜底过，忽略迟到的回复
        this.cancelPending()
        useConnStore().offline = false
        this.typing = false
        this.render(msg.text, msg.card, msg.chips, msg.source ?? null)
      } else if (msg.type === 'error' && pending) {
        this.cancelPending()
        this.typing = false
        this.messages.push({ id: ++msgId, role: 'system', text: msg.message, card: null, done: true })
        this.chips = this.lastChips
        this.busy = false
      }
    },

    async replyLocal(nodeId) {
      const token = run
      const node = script.nodes[nodeId]
      this.typing = true
      await sleep(TYPING_DELAY)
      if (token !== run) return
      this.typing = false
      await this.render(node.reply, node.card ?? null, node.chips ?? null)
    },

    // 逐字打出回复，打完后在气泡下方挂载卡片（Generative UI），再给出下一步的气泡
    async render(text, card, chips, source = null) {
      const token = run
      this.busy = true
      this.messages.push({ id: ++msgId, role: 'advisor', text: '', card: null, source: null, done: false })
      const msg = this.messages[this.messages.length - 1]
      if (reducedMotion()) {
        msg.text = text
      } else {
        for (const ch of text) {
          if (token !== run) return
          msg.text += ch
          await sleep(CHAR_INTERVAL)
        }
      }
      if (token !== run) return
      msg.done = true
      msg.card = card
      msg.source = source                            // 知识库回答的出处，打完字后显示在气泡下方
      this.chips = chips ?? this.lastChips           // 兜底回复不带气泡时，恢复上一步的选项
      if (chips) this.lastChips = chips
      this.busy = false
    },
  },
})
