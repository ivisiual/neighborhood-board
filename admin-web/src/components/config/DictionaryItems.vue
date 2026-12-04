<script setup lang="ts">
import { onMounted, reactive, ref } from 'vue'
import ConfigEditor from './ConfigEditor.vue'
import { useCursorList } from '../../operations/client'
import { can } from '../../session/session'

interface Item { id: string; code: string; label: string; sortOrder: number; enabled: boolean; version: number }
const props = defineProps<{ kind: 'reason' | 'pickup'; label: string }>()
const base = '/api/v1/admin/dictionaries/' + props.kind + '/items'
const items = reactive(useCursorList<Item>(base))
const options = reactive(useCursorList<Item>('/api/v1/admin/form-options/' + props.kind))
const preview = ref(false)
const filters = reactive({ q: '', enabled: '' })
const operation = ref<'new' | 'edit' | 'toggle' | null>(null)
const selected = ref<Item | null>(null)
const form = reactive({ code: '', label: '', sortOrder: 0 as number | string, enabled: true })
const notice = ref('')

onMounted(() => void items.search({}))
function search() {
  notice.value = ''
  return items.search({ ...filters })
}
function edit(row?: Item, toggle = false) {
  notice.value = ''
  selected.value = row || null
  operation.value = !row ? 'new' : toggle ? 'toggle' : 'edit'
  Object.assign(form, row ? { code: row.code, label: row.label, sortOrder: row.sortOrder, enabled: toggle ? !row.enabled : row.enabled }
    : { code: '', label: '', sortOrder: 0, enabled: true })
}
function command() {
  if (!can('dictionaries.write')) return null
  if (!form.label.trim() || !Number.isInteger(form.sortOrder) || Number(form.sortOrder) < 0 || Number(form.sortOrder) > 2147483647) return null
  const body = { label: form.label.trim(), sortOrder: Number(form.sortOrder), enabled: form.enabled }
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
function done(message: string) {
  notice.value = message
  close(true)
}
function togglePreview() {
  preview.value = !preview.value
  if (preview.value) void options.search({})
}
</script>

<template>
  <section class="op-panel">
    <header class="dict-head"><h2>{{ label }}</h2>
      <div class="op-actions">
        <button v-if="can('forms.read')" type="button" class="op-btn" :aria-expanded="preview" @click="togglePreview">{{ preview ? '收起表单预览' : '新表单预览' }}</button>
        <button v-if="can('dictionaries.write')" type="button" class="op-primary" @click="edit()">新增字典项</button>
      </div>
    </header>
    <form class="op-filters" @submit.prevent="search">
      <label>名称或编码<input v-model="filters.q" type="search" maxlength="120"></label>
      <label>状态<select v-model="filters.enabled"><option value="">全部状态</option><option value="true">已启用</option><option value="false">已停用</option></select></label>
      <button type="submit" class="op-btn">查询</button>
    </form>
    <p v-if="notice" class="op-note" role="status">{{ notice }}</p>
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
    <template v-else>
      <div class="op-table-wrap" role="region" tabindex="0" aria-label="字典项">
        <table class="op-table"><thead><tr><th>显示名称</th><th>业务编码</th><th>排序</th><th>状态</th><th v-if="can('dictionaries.write')">操作</th></tr></thead>
          <tbody><tr v-for="row in items.rows" :key="row.id" :data-code="row.code">
            <td>{{ row.label }}</td><td><code>{{ row.code }}</code></td><td>{{ row.sortOrder }}</td><td>{{ row.enabled ? '已启用' : '已停用' }}</td>
            <td v-if="can('dictionaries.write')"><div class="op-actions">
              <button class="op-btn" @click="edit(row)">编辑</button><button class="op-btn" @click="edit(row, true)">{{ row.enabled ? '停用' : '启用' }}</button></div>
            </td></tr>
            <tr v-if="!items.rows.length"><td colspan="5" class="op-note">暂无符合条件的字典项</td></tr>
          </tbody>
        </table>
      </div>
      <nav class="op-pager" aria-label="字典项分页">
        <button class="op-btn" :disabled="items.page === 1" @click="items.prev()">上一页</button><span>第 {{ items.page }} 页</span>
        <button class="op-btn" :disabled="!items.hasNext" @click="items.next()">下一页</button>
      </nav>
    </template>
  </section>
  <ConfigEditor v-if="operation" :title="operation === 'new' ? '新增' + label : operation === 'edit' ? '编辑字典项' : (form.enabled ? '启用' : '停用') + '字典项'"
    :confirm-label="operation === 'toggle' ? (form.enabled ? '确认启用' : '确认停用') : '保存'" :command="command" :danger="operation === 'toggle' && !form.enabled" @close="close" @done="done">
    <template v-if="operation === 'toggle'">
      <strong>{{ form.label }}</strong><p>{{ form.enabled ? '启用后，此项将进入新表单的可选列表。' : '停用后，新表单不能再选择此项，历史记录保留原标签。' }}</p>
    </template>
    <template v-else>
      <label>业务编码<input v-model="form.code" name="code" :readonly="operation !== 'new'" required maxlength="64" pattern="[A-Z][A-Z0-9_]{0,63}" title="大写字母开头，可含大写字母、数字或下划线"></label>
      <label>显示名称<input v-model="form.label" name="label" required maxlength="80"></label>
      <label>排序<input v-model.number="form.sortOrder" name="sortOrder" type="number" min="0" max="2147483647" step="1" required></label>
      <label v-if="operation === 'new'">初始状态<select v-model="form.enabled" name="enabled"><option :value="true">已启用</option><option :value="false">已停用</option></select></label>
    </template>
  </ConfigEditor>
</template>

<style scoped>
.dict-head { display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: 10px; margin: 0 0 18px }
.dict-head h2 { margin: 0 }
.dict-preview { border: 1px solid var(--line); padding: 10px 14px; margin: 10px 0; border-radius: 8px; background: #f5f8f2 }
.dict-preview h3 { margin: 0; font-size: 14px }
.dict-preview ul { padding-left: 20px; margin: 6px 0; overflow-wrap: anywhere }
</style>
