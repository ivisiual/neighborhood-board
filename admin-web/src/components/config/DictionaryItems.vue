<script setup lang="ts">
import ListFilters from '../ListFilters.vue'
import { onMounted, reactive, ref } from 'vue'
import ConfigEditor from './ConfigEditor.vue'
import { useCursorList } from '../../operations/client'
import { can } from '../../session/session'

interface Item { id: string; code: string; label: string; sortOrder: number; enabled: boolean; version: number }
const props = defineProps<{ kind: 'reason' | 'pickup'; label: string }>()
const addLabel = props.kind === 'pickup' ? '新增取餐点' : '新增处置原因'
const exampleCode = props.kind === 'pickup' ? 'EAST_GATE' : 'DUPLICATE_POST'
const changeReason = ref('')
const base = '/api/v1/admin/dictionaries/' + props.kind + '/items'
const items = reactive(useCursorList<Item>(base))
const options = reactive(useCursorList<Item>('/api/v1/admin/form-options/' + props.kind))
const preview = ref(false)
const filtered = ref(false)
const filters = reactive({ q: '', enabled: '' })
const operation = ref<'new' | 'edit' | 'toggle' | null>(null)
const selected = ref<Item | null>(null)
const form = reactive({ code: '', label: '', sortOrder: 0 as number | string, enabled: true })
const notice = ref('')
const savedCode = ref('')

onMounted(() => void items.search({}))
function search() {
  notice.value = ''
  filtered.value = Boolean(filters.q.trim() || filters.enabled)
  return items.search({ ...filters })
}
function resetFilters() {
  filters.q = ''
  filters.enabled = ''
  return search()
}
function edit(row?: Item, toggle = false) {
  notice.value = ''
  changeReason.value = ''
  selected.value = row || null
  operation.value = !row ? 'new' : toggle ? 'toggle' : 'edit'
  Object.assign(form, row ? { code: row.code, label: row.label, sortOrder: row.sortOrder, enabled: toggle ? !row.enabled : row.enabled }
    : { code: '', label: '', sortOrder: 0, enabled: true })
}
function command() {
  const reason = changeReason.value.trim()
  if (!can('dictionaries.write') || !reason) return null
  if (!form.label.trim() || !Number.isInteger(form.sortOrder) || Number(form.sortOrder) < 0 || Number(form.sortOrder) > 2147483647) return null
  const body = { label: form.label.trim(), sortOrder: Number(form.sortOrder), enabled: form.enabled, reason }
  if (operation.value === 'new') {
    if (!/^[A-Z][A-Z0-9_]{0,63}$/.test(form.code.trim())) return null
    return { path: base, method: 'POST' as const, body: { ...body, code: form.code.trim() } }
  }
  if (!selected.value) return null
  return { path: base + '/' + selected.value.id, method: 'PATCH' as const, body: { ...body, version: selected.value.version } }
}
async function refreshItems() {
  const page = items.page
  await items.reload()
  if (items.page === page && page > 1 && !items.loading && !items.error && !items.rows.length) {
    await items.prev()
  }
}
function close(refresh: boolean) {
  operation.value = null
  selected.value = null
  if (refresh) {
    void refreshItems()
    if (preview.value) void options.search({})
  }
}
function done(message: string, saved: boolean) {
  savedCode.value = saved ? form.code.trim() : ''
  notice.value = saved ? message + '「' + form.label.trim() + '」排序为 ' + form.sortOrder + '。' : message
  close(true)
}
function showSaved() {
  filters.q = savedCode.value
  filters.enabled = ''
  void search()
}
function togglePreview() {
  preview.value = !preview.value
  if (preview.value) void options.search({})
}
</script>

<template>
  <section class="op-panel config-list">
    <header class="dict-head"><h2>{{ label }}</h2>
      <div class="op-actions">
        <button v-if="can('forms.read')" type="button" class="op-btn" :aria-expanded="preview" @click="togglePreview">{{ preview ? '收起表单预览' : '新表单预览' }}</button>
        <button v-if="can('dictionaries.write')" type="button" class="op-primary" @click="edit()">{{ addLabel }}</button>
      </div>
    </header>
    <p v-if="can('dictionaries.write')" class="op-note">点击「编辑」可改名称和排序。数字小的排在前面，相同时按业务编码排列。停用只影响新选择。</p>
    <p v-else class="op-note">当前账号仅可查看字典项。</p>
    <ListFilters :applied="items.applied" fallback="全部字典项"
      :labels="{ enabled: { true: '已启用', false: '已停用' } }" @apply="search">
      <label>名称或编码<input v-model="filters.q" type="search" maxlength="120"></label>
      <label>状态<select v-model="filters.enabled"><option value="">全部状态</option><option value="true">已启用</option><option value="false">已停用</option></select></label>
      <button type="submit" class="op-btn">查询</button>
      <button v-if="filtered" type="button" class="op-btn" @click="resetFilters">清除筛选</button>
    </ListFilters>
    <p v-if="notice" class="op-note" role="status">
      {{ notice }}
      <button v-if="savedCode && !items.loading && !items.rows.some(row => row.code === savedCode)" class="op-btn" type="button" @click="showSaved">按编码查找此项</button>
    </p>
    <section v-if="preview" class="dict-preview" aria-label="新表单可用选项">
      <h3>新表单可用选项</h3>
      <p v-if="options.loading" role="status">正在读取…</p>
      <p v-else-if="options.error" class="op-error" role="alert">{{ options.error }} <button type="button" class="op-btn" @click="options.reload()">重试</button></p>
      <template v-else>
        <ul v-if="options.rows.length"><li v-for="opt in options.rows" :key="opt.id">{{ opt.label }}</li></ul>
        <p v-else>目前没有可选项。</p>
        <div v-if="options.hasNext || options.page > 1" class="op-pager">
          <button type="button" class="op-btn" :disabled="options.page === 1" @click="options.prev()">上一页</button>
          <span>第 {{ options.page }} 页</span><button type="button" class="op-btn" :disabled="!options.hasNext" @click="options.next()">下一页</button>
        </div>
      </template>
    </section>
    <p v-if="items.loading" class="op-note" role="status">正在读取字典…</p>
    <div v-else-if="items.error" class="op-error" role="alert">{{ items.error }} <button v-if="!items.forbidden" type="button" class="op-btn" @click="items.reload()">重试</button></div>
    <p v-else-if="!items.rows.length && items.page === 1" class="op-note" role="status">
      <template v-if="filtered">没有符合条件的{{ label }}，请清除筛选后重试。</template>
      <template v-else>尚未配置{{ label }}。<span v-if="can('dictionaries.write')">点击「{{ addLabel }}」添加第一项。</span></template>
    </p>
    <template v-else>
      <div class="op-table-wrap" role="region" tabindex="0" aria-label="字典项">
        <table class="op-table"><thead><tr><th>显示名称</th><th>业务编码</th><th>排序</th><th>状态</th><th v-if="can('dictionaries.write')">操作</th></tr></thead>
          <tbody><tr v-for="row in items.rows" :key="row.id" :data-code="row.code">
            <td>{{ row.label }}</td><td data-label="业务编码"><code>{{ row.code }}</code></td><td data-label="排序">{{ row.sortOrder }}</td>
            <td data-label="状态"><span class="op-badge" :class="{ disabled: !row.enabled }">{{ row.enabled ? '已启用' : '已停用' }}</span></td>
            <td v-if="can('dictionaries.write')"><div class="op-actions">
              <button class="op-btn" @click="edit(row)">编辑</button><button class="op-btn" @click="edit(row, true)">{{ row.enabled ? '停用' : '启用' }}</button></div>
            </td></tr>
            <tr v-if="!items.rows.length"><td :colspan="can('dictionaries.write') ? 5 : 4" class="op-note">本页已无字典项，请返回上一页。</td></tr>
          </tbody>
        </table>
      </div>
      <nav class="op-pager" aria-label="字典项分页">
        <button class="op-btn" :disabled="items.page === 1" @click="items.prev()">上一页</button><span>第 {{ items.page }} 页</span>
        <button class="op-btn" :disabled="!items.hasNext" @click="items.next()">下一页</button>
      </nav>
    </template>
  </section>
  <ConfigEditor v-if="operation" :title="operation === 'new' ? addLabel : operation === 'edit' ? '编辑字典项' : (form.enabled ? '启用' : '停用') + '字典项'"
    :confirm-label="operation === 'toggle' ? (form.enabled ? '确认启用' : '确认停用') : '保存'" :command="command" :danger="operation === 'toggle' && !form.enabled" @close="close" @done="done">
    <template v-if="operation === 'toggle'">
      <strong>{{ form.label }}</strong><p>{{ form.enabled ? '启用后，此项将进入新表单的可选列表。' : '停用后，新表单不能再选择此项，历史记录保留原标签。' }}</p>
    </template>
    <template v-else>
      <label>业务编码<input v-model="form.code" name="code" :readonly="operation !== 'new'" required maxlength="64" :placeholder="exampleCode" pattern="[A-Z][A-Z0-9_]{0,63}" title="大写字母开头，可含大写字母、数字或下划线"><small v-if="operation === 'new'">以大写字母开头，可用数字和下划线。保存后业务编码固定。</small></label>
      <label>显示名称<input v-model="form.label" name="label" required maxlength="80"></label>
      <label>排序<input v-model.number="form.sortOrder" name="sortOrder" type="number" min="0" max="2147483647" step="1" required><small>数字小的选项排在前面。</small></label>
      <label v-if="operation === 'new'">初始状态<select v-model="form.enabled" name="enabled"><option :value="true">已启用</option><option :value="false">已停用</option></select></label>
    </template>
    <label>变更原因<textarea v-model.trim="changeReason" name="reason" required maxlength="240" rows="2" placeholder="简要说明本次调整，供操作审计查阅"></textarea></label>
  </ConfigEditor>
</template>

<style scoped>
.op-badge.disabled { background: #f0f1ef; color: #56635b }
.op-table td:first-child, .op-table code { overflow-wrap: anywhere }
.op-table td:first-child { min-width: 6em }
.op-table code { display: block; min-width: 7em; max-width: 24em }
.dict-head { display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: 10px; margin: 0 0 18px }
.dict-head h2 { margin: 0 }
label small { color: var(--muted); font-weight: 400 }
.dict-preview { border: 1px solid var(--line); padding: 10px 14px; margin: 10px 0; border-radius: 8px; background: #f5f8f2 }
.dict-preview h3 { margin: 0; font-size: 14px }
.dict-preview ul { padding-left: 20px; margin: 6px 0; overflow-wrap: anywhere }
</style>
