import { defineStore } from 'pinia'
import { useCatalogStore } from './catalog'

// 知识库管理后台（接口见 docs/admin-api.md）。管理密钥只放在当前标签页的 sessionStorage，关闭标签页即清除，
// 不写进地址栏，也不放 localStorage；密钥错误（401）时自动清除，回到输入密钥的界面
const KEY_STORAGE = 'eduvision.adminKey'
const readKey = () => {
  try { return sessionStorage.getItem(KEY_STORAGE) || '' } catch { return '' }
}
const writeKey = (key) => {
  try {
    if (key) sessionStorage.setItem(KEY_STORAGE, key)
    else sessionStorage.removeItem(KEY_STORAGE)
  } catch { /* 隐私模式等情况下存不了，只在内存里用 */ }
}

export const CATEGORY_LABEL = { org: '机构', campus: '校区', coach: '老师', course: '课程', policy: '政策', faq: '问答' }
export const ORIGIN_LABEL = { file: '来自文件', admin_edited: '后台改过', admin_new: '后台新增' }
export const FAQ_LABELS = ['基础咨询', '试听与报名', '上课与排课', '教学与效果', '价格与服务', '后台补录']

const detailOf = (data, status) => {
  if (typeof data?.detail === 'string') return data.detail
  if (typeof data?.detail?.message === 'string') return data.detail.message
  if (Array.isArray(data?.detail)) return data.detail.map((d) => d.msg).join('；')
  return `请求失败（${status}）`
}

export const useAdminStore = defineStore('admin', {
  state: () => ({
    key: readKey(),
    open: false,              // 演示页 / 驾驶舱右侧是否切到"知识库管理"
    tab: 'gaps',              // gaps 盲区补录 / entities 资料管理 / uploads 资料导入
    focusQuery: null,         // 从"未命中预警"点"去补录"时要选中的问题
    focusEntityId: null,      // 从盲区补录跳到资料管理时要打开编辑的资料
    gapStatus: 'open',
    gaps: [],
    gapTotal: 0,
    openGapTotal: null,       // 待处理盲区数（标签上的数字）
    entities: [],
    entityTotal: 0,
    filters: { category: '', is_active: '', origin: '', q: '' },
    page: 0,
    pageSize: 12,
  }),
  getters: {
    authed: (s) => Boolean(s.key),
  },
  actions: {
    async api(method, path, body) {
      const form = body instanceof FormData                 // 上传文件：浏览器自己设置 multipart 的 Content-Type
      const res = await fetch(path, {
        method,
        headers: { 'X-Admin-Key': this.key, ...(body && !form ? { 'Content-Type': 'application/json' } : {}) },
        body: form ? body : body ? JSON.stringify(body) : undefined,
      })
      if (res.status === 204) return null
      const data = await res.json().catch(() => ({}))
      if (!res.ok) {
        if (res.status === 401) this.logout()
        const err = new Error(detailOf(data, res.status))
        err.existing = data?.detail?.existing ?? null      // 已有同一问题的问答（写答案时冲突）
        throw err
      }
      return data
    },
    async login(key) {
      this.key = key.trim()
      try {
        await this.api('GET', '/api/knowledge/gaps?limit=1')
        writeKey(this.key)
        return ''
      } catch (e) {
        this.key = ''
        return e.message
      }
    },
    logout() {
      this.key = ''
      writeKey('')
    },
    openPanel(query = null) {
      this.open = true
      this.tab = 'gaps'
      this.gapStatus = 'open'
      this.focusQuery = query
    },
    closePanel() {
      this.open = false
    },
    editEntity(entityId) {      // 切到资料管理并打开这条资料的编辑抽屉
      this.focusEntityId = entityId
      this.tab = 'entities'
    },

    // ---------- 盲区补录 ----------
    async loadGaps() {
      const r = await this.api('GET', `/api/knowledge/gaps?status=${this.gapStatus}&limit=100`)
      this.gaps = r.items
      this.gapTotal = r.total
      if (this.gapStatus === 'open') this.openGapTotal = r.total
    },
    async afterGapChange(result = null) {
      await this.loadGaps()
      if (result) await useCatalogStore().load()
      return result
    },
    answerGap(id, body) {
      return this.api('POST', `/api/knowledge/gaps/${id}/answer`, body).then((r) => this.afterGapChange(r))
    },
    linkGap(id, entityId) {
      return this.api('POST', `/api/knowledge/gaps/${id}/link`, { entity_id: entityId }).then((r) => this.afterGapChange(r))
    },
    resolveGap(id) {
      return this.api('POST', `/api/knowledge/gaps/${id}/resolve`).then(() => this.afterGapChange())
    },
    reopenGap(id) {
      return this.api('POST', `/api/knowledge/gaps/${id}/reopen`).then(() => this.afterGapChange())
    },
    ignoreGap(id) {
      return this.api('DELETE', `/api/knowledge/gaps/${id}`).then(() => this.afterGapChange())
    },
    candidates(q, k = 3) {
      return this.api('GET', `/api/knowledge/search?q=${encodeURIComponent(q)}&k=${k}`)
    },

    // ---------- 资料导入 ----------
    listUploads() {
      return this.api('GET', '/api/knowledge/uploads')
    },
    uploadFiles(files) {
      const body = new FormData()
      for (const f of files) body.append('files', f)
      return this.api('POST', '/api/knowledge/uploads', body)
    },
    deleteUpload(fileId) {
      return this.api('DELETE', `/api/knowledge/uploads/${fileId}`)
    },
    estimateParse(fileId) {
      return this.api('GET', `/api/knowledge/uploads/${fileId}/estimate`)
    },
    startParse(fileId) {
      return this.api('POST', `/api/knowledge/uploads/${fileId}/parse`)
    },
    parseResult(fileId) {
      return this.api('GET', `/api/knowledge/uploads/${fileId}/result`)
    },

    // ---------- 草稿审核入库 ----------
    saveDraft(draftId, entity) {
      return this.api('PUT', `/api/knowledge/drafts/${draftId}`, entity)
    },
    importDraft(draftId, body) {
      return this.api('POST', `/api/knowledge/drafts/${draftId}/import`, body).then(async (r) => { await useCatalogStore().load(); return r })
    },
    mergeDraft(draftId, entityId, mode) {
      return this.api('POST', `/api/knowledge/drafts/${draftId}/merge`, { entity_id: entityId, mode })
        .then(async (r) => { await useCatalogStore().load(); return r })
    },
    discardDraft(draftId) {
      return this.api('POST', `/api/knowledge/drafts/${draftId}/discard`)
    },
    restoreDraft(draftId) {
      return this.api('POST', `/api/knowledge/drafts/${draftId}/restore`)
    },

    // ---------- 资料管理 ----------
    async loadEntities() {
      const p = new URLSearchParams({ limit: this.pageSize, offset: this.page * this.pageSize })
      for (const [k, v] of Object.entries(this.filters)) if (v !== '') p.set(k, v)
      const r = await this.api('GET', `/api/knowledge/entities?${p}`)
      this.entities = r.items
      this.entityTotal = r.total
    },
    async afterEntityChange(result) {
      await this.loadEntities()
      await useCatalogStore().load()      // 家长端方案卡、价格卡立即用上新数据
      return result
    },
    getEntity(id) {
      return this.api('GET', `/api/knowledge/entities/${id}`)
    },
    saveEntity(id, patch) {
      return this.api('PUT', `/api/knowledge/entities/${id}`, patch).then((r) => this.afterEntityChange(r))
    },
    createEntity(body) {
      return this.api('POST', '/api/knowledge/entities', body).then((r) => this.afterEntityChange(r))
    },
    setActive(id, active) {
      return this.api('POST', `/api/knowledge/entities/${id}/${active ? 'activate' : 'deactivate'}`)
        .then((r) => this.afterEntityChange(r))
    },
    deleteEntity(id) {
      return this.api('DELETE', `/api/knowledge/entities/${id}`).then(() => this.afterEntityChange(null))
    },
  },
})
