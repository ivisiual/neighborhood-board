<script setup lang="ts">
import ListFilters from '../components/ListFilters.vue'
import { onMounted, reactive, ref, shallowRef } from 'vue'
import { shanghaiClock, shanghaiDay, shiftDay } from '../metrics/range'
import { useCursorList } from '../operations/client'

interface Audit {
  auditId: string
  actorId: string
  action: string
  objectType: string
  objectId: string
  reason: string | null
  occurredAt: string
  traceId: string
  beforeSummary: Record<string, string | boolean | number | null>
  afterSummary: Audit['beforeSummary']
}

const actions: Record<string, string> = {
  'account.change': '调整管理员账号', 'flag.update': '更改功能开关',
  'dict.create': '新增字典项', 'dict.update': '更新字典项', 'order.complete': '登记订单交接',
  'member.review': '审核住户', 'post.pin': '更改置顶', 'post.hide': '下架帖子', 'comment.hide': '隐藏留言',
  'knowledge.create': '新建知识', 'knowledge.edit': '修改知识', 'knowledge.publish': '发布知识',
  'knowledge.retry': '重试索引', 'knowledge.withdraw': '撤回知识',
}
const objects: Record<string, string> = {
  account: '管理员账号', feature_flag: '功能开关', dictionary: '字典项', knowledge: '知识文档',
  order: '订单', member: '住户', post: '帖子', comment: '留言',
}
const fields: Record<string, string> = {
  state: '状态', enabled: '启用', role: '角色', label: '名称', pinned: '置顶',
  type: '字典类型', code: '业务编码', sortOrder: '排序', version: '版本', reasonLabel: '原因标签', publishedVersion: '发布版本',
}
const selected = shallowRef<Audit | null>(null)
const dialog = ref<HTMLDialogElement>()
const filters = reactive({ actorId: '', objectType: '', objectId: '', action: '', from: '', through: '' })
const validation = ref('')
const { rows, applied, page, hasNext, loading, error, forbidden, search, reload, prev, next } = useCursorList<Audit>('/api/v1/admin/audit')

function query() {
  const { from, through, actorId, action, objectType, objectId } = filters
  validation.value = ''
  if (Boolean(from) !== Boolean(through) || (from && (through < from || through > shiftDay(from, 365)))) {
    validation.value = '请选择完整的起止日期，最多可查 366 天。'
    return
  }
  return search({ from, to: through ? shiftDay(through, 1) : '', actorId, action, objectType, objectId })
}
function reset() {
  Object.assign(filters, { actorId: '', objectType: '', objectId: '', action: '', from: '', through: '' })
  return query()
}
function open(row: Audit) {
  selected.value = row
  dialog.value?.showModal()
}
function summaryFields(row: Audit) {
  return Object.keys(fields).filter(key => key in row.beforeSummary || key in row.afterSummary)
}
function value(key: string, input: string | number | boolean | null | undefined) {
  if (input == null) return '—'
  if (key === 'type' && input === 'pickup') return '公共取餐点'
  if (key === 'type' && input === 'reason') return '内容处置原因'
  if (typeof input === 'boolean') return input ? '是' : '否'
  return input
}
function at(date: string) { return shanghaiDay(date) + ' ' + shanghaiClock(date) }
onMounted(query)
</script>

<template>
  <section class="ops-page">
    <header class="page-toolbar"><h1>操作审计</h1></header>
    <section class="op-panel">
      <ListFilters :applied="applied" fallback="全部操作"
        :labels="{ action: actions, objectType: objects }" @apply="query">
        <label>操作动作<select v-model="filters.action"><option value="">全部动作</option>
          <option v-for="(label, code) in actions" :key="code" :value="code">{{ label }}</option>
        </select></label>
        <label>对象类型<select v-model="filters.objectType"><option value="">全部对象</option>
          <option v-for="(label, code) in objects" :key="code" :value="code">{{ label }}</option>
        </select></label>
        <label>对象编号<input v-model.trim="filters.objectId" type="search" maxlength="128" placeholder="编号或开关编码" title="请输入完整编号或开关编码"></label>
        <label>操作者编号<input v-model.trim="filters.actorId" type="search" pattern="[0-9A-Fa-f]{8}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{12}" title="请输入完整的管理员 UUID" placeholder="管理员 UUID"></label>
        <label>开始日期<input v-model="filters.from" type="date" :max="filters.through || undefined"></label>
        <label>结束日期<input v-model="filters.through" type="date" :min="filters.from || undefined"></label>
        <div class="op-actions"><button class="op-btn op-primary" type="submit">查询</button><button class="op-btn" type="button" @click="reset">重置</button></div>
      </ListFilters>
      <p v-if="validation" class="op-error" role="alert">{{ validation }}</p>
      <p v-if="loading" class="op-note" role="status">正在读取审计记录…</p>
      <div v-else-if="error" class="op-error" role="alert">{{ error }} <button v-if="!forbidden" class="op-btn" @click="reload">重试</button></div>
      <p v-else-if="!rows.length" class="op-note">暂无符合条件的审计记录。</p>
      <div v-else class="op-table-wrap config-list" role="region" aria-label="审计记录" tabindex="0">
        <table class="op-table audit-table"><thead><tr><th>时间（北京）</th><th>动作</th><th>对象</th><th>操作者</th><th>原因</th><th>详情</th></tr></thead>
          <tbody><tr v-for="row in rows" :key="row.auditId" :data-audit-id="row.auditId">
            <td data-label="时间（北京）">{{ at(row.occurredAt) }}</td><td data-label="动作">{{ actions[row.action] ?? row.action }}</td>
            <td data-label="对象"><span class="audit-object">{{ objects[row.objectType] ?? row.objectType }}<small :title="row.objectId">{{ row.objectId }}</small></span></td>
            <td data-label="操作者"><code :title="row.actorId">{{ row.actorId.slice(0, 4) }}…{{ row.actorId.slice(-8) }}</code></td>
            <td data-label="原因" class="audit-reason">{{ row.reason ?? '—' }}</td>
            <td data-label="详情"><button class="op-btn" @click="open(row)">查看详情</button></td>
          </tr></tbody>
        </table>
      </div>
      <nav v-if="!forbidden" class="op-pager" aria-label="审计分页">
        <button class="op-btn" :disabled="loading || page === 1" @click="prev">上一页</button><span>第 {{ page }} 页</span>
        <button class="op-btn" :disabled="loading || !hasNext" @click="next">下一页</button>
      </nav>
    </section>
    <dialog ref="dialog" class="audit-dialog" aria-labelledby="audit-heading" @close="selected = null">
      <template v-if="selected">
        <header class="page-toolbar"><h2 id="audit-heading">审计详情</h2><button class="op-btn" @click="dialog?.close()">关闭</button></header>
        <dl><dt>操作动作</dt><dd>{{ actions[selected.action] ?? selected.action }} · {{ selected.action }}</dd>
          <dt>操作时间</dt><dd>{{ at(selected.occurredAt) }}（北京时间）</dd>
          <dt>操作者编号</dt><dd>{{ selected.actorId }}</dd><dt>对象类型</dt><dd>{{ objects[selected.objectType] ?? selected.objectType }}</dd>
          <dt>对象编号</dt><dd>{{ selected.objectId }}</dd><dt>操作原因</dt><dd>{{ selected.reason ?? '—' }}</dd>
          <dt>追踪编号</dt><dd>{{ selected.traceId }}</dd>
        </dl>
        <table v-if="summaryFields(selected).length" class="op-table"><thead><tr><th>字段</th><th>变更前</th><th>变更后</th></tr></thead>
          <tbody><tr v-for="key in summaryFields(selected)" :key="key"><th scope="row">{{ fields[key] }}</th>
            <td>{{ value(key, selected.beforeSummary[key]) }}</td><td>{{ value(key, selected.afterSummary[key]) }}</td>
          </tr></tbody>
        </table>
        <p v-else class="op-note">此记录没有变更摘要。</p>
      </template>
    </dialog>
  </section>
</template>

<style scoped>
@media (min-width: 961px) {
  .audit-table { min-width: 640px }
  .audit-table .audit-reason { max-width: 16em }
}
.audit-table td { overflow-wrap: anywhere }
.audit-object { min-width: 0; max-width: 100% }
.audit-table small { display: block; color: var(--muted); max-width: 13em; overflow: hidden; text-overflow: ellipsis; white-space: nowrap }
.audit-dialog { width: min(560px, calc(100% - 28px)); max-height: 85dvh; padding: 22px; color: inherit; border: 1px solid var(--line); border-radius: 12px }
.audit-dialog::backdrop { background: #172d2659 }
.audit-dialog h2 { margin: 0; font-size: 20px }
.audit-dialog dl { display: grid; grid-template-columns: max-content minmax(0,1fr); gap: 8px 14px }
.audit-dialog dt { color: var(--muted) }
.audit-dialog dd { margin: 0; overflow-wrap: anywhere }
.audit-dialog td { overflow-wrap: anywhere }
</style>
