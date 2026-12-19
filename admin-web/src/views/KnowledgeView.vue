<script setup lang="ts">
import ListFilters from '../components/ListFilters.vue'
import { computed, nextTick, onBeforeUnmount, onMounted, ref, shallowRef } from 'vue'
import { StaleResponse } from '../api/client'
import { HttpError, read, useCursorList, write } from '../operations/client'
import KnowledgeImport from '../components/KnowledgeImport.vue'
import KnowledgeTrial from '../components/KnowledgeTrial.vue'
import { can } from '../session/session'

type Section = { section: string, text: string }
type Status = 'draft' | 'published' | 'withdrawn'
type IndexStatus = 'draft' | 'queued' | 'indexing' | 'ready' | 'failed'
interface Knowledge {
  docId: string
  version: number
  title: string
  sections: Section[]
  status: Status
  publishedVersion: number | null
  indexStatus: IndexStatus
  updatedAt: string
}
type Mode = 'create' | 'edit' | 'preview' | 'publish' | 'retry' | 'sync' | 'withdraw'

const base = '/api/v1/admin/knowledge'
const localStudio = import.meta.env.DEV && ['localhost', '127.0.0.1'].includes(window.location.hostname)
  ? 'http://127.0.0.1:8020/' : ''
const states: Record<Status, string> = { draft: '草稿', published: '已发布', withdrawn: '已撤回' }
const indexes: Record<IndexStatus, string> = {
  draft: '待发布', queued: '排队中', indexing: '索引中', ready: '已就绪', failed: '索引失败',
}
const actions: Record<Mode, string> = {
  create: '新增规则', edit: '编辑规则草稿', preview: '预览最新内容', publish: '发布规则', retry: '重试索引', sync: '重新同步', withdraw: '撤回规则',
}
const confirmLabels: Record<Mode, string> = {
  create: '保存草稿', edit: '保存草稿', preview: '', publish: '确认发布', retry: '确认重试', sync: '确认同步', withdraw: '确认撤回',
}
const time = new Intl.DateTimeFormat('zh-CN', {
  timeZone: 'Asia/Shanghai', year: 'numeric', month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit', hour12: false,
})
const filtered = ref(false)
const query = ref('')
const status = ref<Status | ''>('')
const { rows, applied, loading, error, search, reload, page, prev, next, hasNext } = useCursorList<Knowledge>(base)
const panel = ref<HTMLDialogElement>()
const mode = ref<Mode>('preview')
const doc = shallowRef<Knowledge | null>(null)
const readBusy = ref(false)
const busy = ref(false)
const problem = ref('')
const problemNotice = ref<HTMLElement>()

async function showSaveProblem(message: string) {
  problem.value = message
  await nextTick()
  if (panel.value?.open) {
    panel.value.scrollTop = 0
    problemNotice.value?.focus({ preventScroll: true })
  }
}
const notice = ref('')
const conflict = ref(false)
const title = ref('')
const sections = ref<Section[]>([])
const uncertain = ref(false)
const editor = computed(() => mode.value === 'create' || mode.value === 'edit')
let generation = 0
let attempt: { path: string, body: object, key: string, method: 'POST' | 'PATCH' } | null = null
let selectedId = ''

const hasDraft = computed(() => Boolean(title.value.trim() || sections.value.some(s => s.section.trim() || s.text.trim())))
const draft = computed(() => {
  const name = title.value.trim()
  const entries = sections.value.map(item => ({ section: item.section.trim(), text: item.text.trim() }))
  if (!name || !entries.length || entries.some(item => !item.section || !item.text)) return null
  return { title: name, sections: entries }
})
type ImportPreview = { title: string, sections: Section[], chunks: Section[], duplicateTitle: string | null, vectorEnabled: boolean }
async function loadPreview(file: File) {
  const form = new FormData()
  form.append('file', file)
  return write<ImportPreview>(base + '/preview', form, crypto.randomUUID())
}
function applyDocument(value: Pick<ImportPreview, 'title' | 'sections'>) {
  if (mode.value !== 'create' || !panel.value?.open || busy.value || uncertain.value || conflict.value) return
  title.value = value.title
  sections.value = value.sections.map(s => ({ ...s }))
  problem.value = ''
}

function published(row: Knowledge) {
  return row.publishedVersion === null ? '暂无生效版本' : 'v' + row.publishedVersion
}
function available(row: Knowledge, action: Mode): boolean {
  if (action === 'preview') return true
  if (!can('knowledge.write')) return false
  if (action === 'withdraw') return row.publishedVersion !== null
  if (action === 'edit') return row.indexStatus !== 'queued' && row.indexStatus !== 'indexing'
  if (action === 'sync') return row.status === 'published' && row.publishedVersion !== null && row.indexStatus === 'ready'
  if (action === 'retry') return row.indexStatus === 'failed' && row.status !== 'withdrawn'
  // A withdrawn document can have a fresh draft (or failed replacement) awaiting publication.
  return action === 'publish' && (row.indexStatus === 'draft' || (row.indexStatus === 'failed' && row.status === 'withdrawn'))
}
function applyFilters() {
  notice.value = ''
  filtered.value = Boolean(query.value.trim() || status.value)
  return search({ q: query.value, status: status.value })
}
function resetFilters(keepNotice = false) {
  if (!keepNotice) notice.value = ''
  query.value = ''
  status.value = ''
  filtered.value = false
  return search({})
}
function close() {
  if (busy.value) return
  const refresh = uncertain.value || conflict.value
  generation++
  panel.value?.close()
  doc.value = null
  selectedId = ''
  sections.value = []
  attempt = null
  uncertain.value = false
  if (refresh) void reload()
}
async function open(nextMode: Mode, id = '') {
  const ticket = ++generation
  mode.value = nextMode
  selectedId = id
  doc.value = null
  readBusy.value = Boolean(id)
  problem.value = ''
  conflict.value = false
  uncertain.value = false
  title.value = ''
  sections.value = [{ section: '', text: '' }]
  attempt = null
  if (!panel.value?.open) panel.value?.showModal()
  if (!id) return
  try {
    const current = await read<Knowledge>(base + '/' + encodeURIComponent(id))
    if (ticket !== generation) return
    doc.value = current
    if (!available(current, nextMode)) {
      mode.value = 'preview'
      problem.value = '条目状态已变化，请核对最新内容。'
      void reload()
    }
    title.value = current.title
    sections.value = current.sections.map(item => ({ ...item }))
  } catch (cause) {
    if (ticket !== generation || cause instanceof StaleResponse) return
    problem.value = cause instanceof HttpError ? cause.message : '条目读取失败，请重试。'
  } finally {
    if (ticket === generation) readBusy.value = false
  }
}

async function save() {
  const action = mode.value
  if (busy.value || readBusy.value || conflict.value || action === 'preview' || !can('knowledge.write')) return
  const current = doc.value
  if (action !== 'create' && (!current || !available(current, action))) return
  if (!attempt) {
    let path = current ? base + '/' + encodeURIComponent(current.docId) : base
    let body: object = current ? { version: current.version } : {}
    if (editor.value) {
      if (!draft.value) {
        await showSaveProblem('请填写规则标题和每一节的标题、正文。')
        return
      }
      body = { ...body, ...draft.value }
    } else path += '/' + (action === 'sync' ? 'retry' : action)
    attempt = { path, body, method: action === 'edit' ? 'PATCH' : 'POST', key: crypto.randomUUID() }
  }
  const ticket = generation
  busy.value = true
  problem.value = ''
  try {
    const saved = await write<Knowledge>(attempt.path, attempt.body, attempt.key, attempt.method)
    if (generation !== ticket) return
    if (editor.value) notice.value = '《' + saved.title + '》草稿已保存。确认内容后请点击「发布」。'
    else if (action === 'withdraw') notice.value = '已撤回 · ' + saved.title
    else if (saved.indexStatus === 'failed') notice.value = '索引失败。' +
      (saved.publishedVersion === null ? '此条目暂无生效版本。' : '客服仍引用 v' + saved.publishedVersion + '。')
    else if (action === 'sync' && saved.indexStatus === 'ready') notice.value = '《' + saved.title + '》已重新同步 · ' + published(saved)
    else if (saved.indexStatus === 'ready') notice.value = saved.title + ' 已发布 · ' + published(saved)
    else notice.value = '发布请求已受理，当前状态为' + indexes[saved.indexStatus] + '。'
    busy.value = false
    uncertain.value = false
    close()
    if (action === 'create') {
      // The new draft may be hidden by a publication filter or a later page.
      await resetFilters(true)
    } else {
      await reload()
      if (page.value > 1 && !loading.value && !error.value && !rows.value.length) await prev()
    }
  } catch (cause) {
    if (generation !== ticket || cause instanceof StaleResponse) return
    if (!(cause instanceof HttpError) || cause.status >= 500) {
      uncertain.value = true
      await showSaveProblem((cause instanceof HttpError ? cause.message + ' ' : '') +
        '提交结果尚未确认，可用原请求重试，或关闭后核对最新条目。')
    } else {
      attempt = null
      uncertain.value = false
      conflict.value = cause.status === 409 || cause.status === 404 || cause.status === 403
      await showSaveProblem(cause.status === 409 ? '知识已更新，请重新读取条目并核对后再操作。' : cause.message)
    }
  } finally {
    if (ticket === generation) busy.value = false
  }
}
onMounted(applyFilters)
onBeforeUnmount(() => { generation++ })
</script>

<template>
  <section class="ops-page">
    <header class="page-toolbar"><h1>社区规则与客服知识</h1>
      <div v-if="can('knowledge.write')" class="op-actions">
        <span v-if="localStudio" class="studio-link">
          <a :href="localStudio" target="_blank" rel="noopener noreferrer">Agent 调试台 ↗</a>
          <small>独立演示库</small>
        </span>
        <button type="button" class="op-primary" @click="open('create')">新增规则</button>
      </div>
    </header>
    <p class="rules-help">客服仅引用本小区已发布且当前对住户可见的规则。住户可点击回答中的引用，查看对应版本的原文。</p>
    <section class="op-panel config-list">
      <ListFilters :applied="applied" fallback="全部规则"
        :labels="{ status: states }" @apply="applyFilters">
        <label>规则标题<input v-model="query" type="search" maxlength="120" placeholder="搜索规则标题"></label>
        <label>发布状态<select v-model="status"><option value="">全部状态</option><option v-for="(label, value) in states" :key="value" :value="value">{{ label }}</option></select></label>
        <button type="submit" class="op-btn">查询</button>
        <button v-if="filtered" type="button" class="op-btn" @click="resetFilters()">清除筛选</button>
      </ListFilters>
      <p v-if="notice" role="status" class="op-note">{{ notice }}</p>
      <p v-if="loading" role="status" class="op-note">正在读取知识条目…</p>
      <p v-else-if="error" role="alert" class="op-error">{{ error }} <button type="button" class="op-btn" @click="reload">重试</button></p>
      <p v-else-if="!rows.length && page === 1" class="op-note" role="status">
        <template v-if="filtered">没有符合条件的规则，请清除筛选后重试。</template>
        <template v-else>本小区尚未配置规则。<span v-if="can('knowledge.write')">点击「新增规则」撰写草稿。</span></template>
      </p>
      <template v-else>
        <div class="op-table-wrap" tabindex="0" role="region" aria-label="知识列表">
          <table class="op-table knowledge-table"><thead><tr><th>规则标题</th><th>发布状态</th><th>住户可见版本</th><th>最新内容</th><th>更新时间</th><th>操作</th></tr></thead><tbody>
            <tr v-for="row in rows" :key="row.docId" :data-doc-id="row.docId">
              <td>{{ row.title }}</td><td data-label="发布状态"><span class="op-badge">{{ states[row.status] }}</span></td>
              <td data-label="住户可见版本">{{ published(row) }}</td><td data-label="最新内容">{{ row.status === 'withdrawn' && row.indexStatus === 'ready' ? '已下线' : indexes[row.indexStatus] }}</td><td data-label="更新时间">{{ time.format(new Date(row.updatedAt)) }}</td>
              <td><div class="op-actions">
                <button class="op-btn" @click="open('preview', row.docId)">预览</button>
                <button v-if="available(row, 'edit')" class="op-btn" @click="open('edit', row.docId)">编辑</button>
                <button v-if="available(row, 'publish')" class="op-btn" @click="open('publish', row.docId)">发布</button>
                <button v-if="available(row, 'retry')" class="op-btn" @click="open('retry', row.docId)">重试索引</button>
                <button v-if="available(row, 'sync')" class="op-btn" @click="open('sync', row.docId)">重新同步</button>
                <button v-if="available(row, 'withdraw')" class="op-danger" @click="open('withdraw', row.docId)">撤回</button>
              </div></td>
            </tr><tr v-if="!rows.length"><td colspan="6" class="op-note">暂无符合条件的知识条目</td></tr>
          </tbody></table>
        </div>
        <nav class="op-pager" aria-label="知识列表分页"><button class="op-btn" :disabled="page <= 1" @click="prev">上一页</button><span>第 {{ page }} 页</span>
          <button class="op-btn" :disabled="!hasNext" @click="next">下一页</button></nav>
      </template>
    </section>
    <dialog ref="panel" class="knowledge-dialog" aria-labelledby="knowledge-heading" @cancel.prevent="close">
      <header class="page-toolbar"><h2 id="knowledge-heading">{{ actions[mode] }}</h2><button type="button" class="op-btn" :disabled="busy" @click="close">关闭</button></header>
      <p v-if="problem" ref="problemNotice" class="op-error" role="alert" tabindex="-1">{{ problem }}</p>
      <p v-if="readBusy" role="status">正在读取规则…</p>
      <button v-else-if="selectedId && (!doc || conflict)" class="op-btn" @click="open(mode, selectedId)">重新读取条目</button>
      <form v-if="!readBusy && (doc || mode === 'create')" @submit.prevent="save">
        <p v-if="doc" class="op-note">住户可见版本 · {{ published(doc) }}</p>
        <fieldset v-if="editor" class="editor" :disabled="busy || uncertain || conflict">
          <p class="op-note">草稿仅供后台预览。发布并完成索引后，新内容才会生效。</p>
          <KnowledgeImport v-if="mode === 'create' && sections.length && can('knowledge.write')" :key="generation"
            :load-preview="loadPreview" :has-draft="hasDraft" @apply="applyDocument" />
          <label>规则标题<input v-model="title" name="title" required maxlength="160" placeholder="例如，公共取餐点使用规则"></label>
          <KnowledgeTrial v-if="sections.length && can('knowledge.write')" :key="generation"
            :endpoint="base + '/test'" :draft="draft" />
          <section v-for="(item, i) in sections" :key="i" class="section-editor">
            <div class="section-head"><h3>第 {{ i + 1 }} 节</h3><button v-if="sections.length > 1" type="button" class="op-btn" @click="sections.splice(i, 1)">移除本节</button></div>
            <label>章节标题<input v-model="item.section" name="section" required maxlength="160" placeholder="例如，取餐时间"></label>
            <label>正文<textarea v-model="item.text" name="text" required rows="4" maxlength="6000"></textarea></label>
          </section>
          <button v-if="sections.length < 100" type="button" class="op-btn" @click="sections.push({ section: '', text: '' })">添加章节</button>
        </fieldset>
        <template v-else-if="doc">
          <p v-if="doc.publishedVersion !== null && doc.indexStatus !== 'ready'" class="op-note">以下是尚未生效的最新内容。住户仍可查看 v{{ doc.publishedVersion }}。</p>
          <h3>{{ doc.title }}</h3>
          <article v-for="(s, i) in doc.sections" :key="i" class="section-preview"><h4>{{ s.section }}</h4><p>{{ s.text }}</p></article>
          <p v-if="mode === 'publish' || mode === 'retry'" class="op-note">索引成功后，客服会引用本次发布的内容。</p>
          <p v-if="mode === 'sync'" class="op-note">仅将已发布的 v{{ doc.publishedVersion }} 重新同步到客服索引，不会生成新版本。</p>
          <p v-if="mode === 'withdraw'" class="op-error">撤回后，客服将停止引用这条规则，住户也无法再打开 v{{ doc.publishedVersion }} 的原文。</p>
        </template>
        <button v-if="mode !== 'preview'" type="submit" :class="mode === 'withdraw' ? 'op-danger' : 'op-primary'" :disabled="busy || conflict">
          {{ busy ? '正在提交…' : uncertain ? '重试本次请求' : confirmLabels[mode] }}
        </button>
      </form>
    </dialog>
  </section>
</template>

<style scoped>
.page-toolbar { flex-wrap: wrap }
.studio-link { display: grid; font-size: 14px; color: var(--muted); margin-right: 6px }
.studio-link a { color: var(--deep); font-weight: 600 }
.rules-help { color: var(--muted); margin: -6px 0 18px; font-size: 14px }
@media (min-width: 961px) { .knowledge-table { min-width: 650px } }
.knowledge-table td .op-actions { flex-wrap: wrap }
.knowledge-table td:first-child { overflow-wrap: anywhere; min-width: 8em }
.knowledge-dialog { width: min(560px, calc(100% - 28px)); max-height: 85dvh; padding: 22px; border: 1px solid var(--line); border-radius: 14px; color: inherit }
.knowledge-dialog::backdrop { background: #172d2659 }
.knowledge-dialog h2, .knowledge-dialog h3, .knowledge-dialog h4 { margin: 0; overflow-wrap: anywhere }
.editor { padding: 0; border: 0; min-width: 0; margin: 0 0 14px }
.editor label { display: grid; gap: 4px; margin-block: 8px; font-weight: 600 }
.editor textarea { resize: vertical }
.section-editor,.section-preview { border-top: 1px solid var(--line); margin-block: 12px; padding-top: 12px }
.section-head { display: flex; align-items: center; justify-content: space-between }
.section-head h3 { font-size: 15px }
.section-preview p { white-space: pre-wrap; overflow-wrap: anywhere }
</style>
