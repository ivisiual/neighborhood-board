<script setup lang="ts">
import ListFilters from '../components/ListFilters.vue'
import { computed, onBeforeUnmount, onMounted, reactive, ref, shallowRef } from 'vue'
import { StaleResponse } from '../api/client'
import type { AdminRole } from '../api/types'
import { roleLabel } from '../metrics/format'
import { HttpError, useCursorList, write } from '../operations/client'
import { can, state } from '../session/session'

interface Account {
  accountId: string
  username: string
  role: AdminRole
  enabled: boolean
  version: number
}
interface PresetRole {
  role: AdminRole
  label: string
  permissions: string[]
}
interface Change {
  role?: AdminRole
  enabled?: boolean
  reason: string
  version: number
}

const base = '/api/v1/admin/accounts'
const accounts = useCursorList<Account>(base)
const matrix = useCursorList<PresetRole>('/api/v1/admin/roles')
const { rows, applied, page, hasNext, loading, error } = accounts
const presets = matrix.rows
const tab = ref<'accounts' | 'roles'>(can('accounts.read') ? 'accounts' : 'roles')
const filters = reactive({ q: '', role: '', enabled: '' })
const roleCodes: AdminRole[] = ['super', 'ops', 'viewer']
const roleNames = Object.fromEntries(roleCodes.map(code => [code, roleLabel(code)]))
const permissionLabels: Record<string, string> = {
  'metrics.read': '查看运营看板', 'events.read': '查看每日明细',
  'orders.read': '查询订单', 'orders.complete': '登记交接',
  'members.read': '查看住户', 'members.review': '审核住户资格',
  'posts.read': '查看帖子', 'posts.moderate': '处置帖子',
  'comments.read': '查看留言', 'comments.moderate': '处置留言',
  'knowledge.read': '查看客服知识', 'knowledge.write': '维护客服知识',
  'forms.read': '读取业务表单选项', 'accounts.read': '查看管理账号',
  'accounts.write': '变更管理账号', 'roles.read': '查看角色权限',
  'flags.read': '查看功能开关', 'flags.write': '修改功能开关',
  'dictionaries.read': '查看数据字典', 'dictionaries.write': '维护数据字典',
  'audit.read': '查看操作审计',
}
const permissionKeys = computed(() => [...new Set(presets.value.flatMap(role => role.permissions))])
const notice = ref('')
const dialog = ref<HTMLDialogElement | null>(null)
const selected = shallowRef<Account | null>(null)
const form = reactive({ role: 'viewer' as AdminRole, enabled: true, reason: '' })
const changed = computed(() => selected.value &&
  (form.role !== selected.value.role || form.enabled !== selected.value.enabled))
const saving = ref(false)
const uncertain = ref(false)
const editError = ref('')
let submission: { key: string, body: Change } | null = null
let active = true
onBeforeUnmount(() => { active = false })

function search() {
  notice.value = ''
  return accounts.search({ ...filters })
}
function showAccounts() {
  if (window.matchMedia('(max-width: 600px)').matches) Object.assign(filters, applied.value)
  tab.value = 'accounts'
  void search()
}
function resetFilters() {
  Object.assign(filters, { q: '', role: '', enabled: '' })
  void search()
}
function showRoles() {
  tab.value = 'roles'
  void matrix.search({})
}
onMounted(() => {
  if (tab.value === 'accounts') void search()
  else if (can('roles.read')) void matrix.search({})
})
function edit(account: Account) {
  if (!can('accounts.write') || account.accountId === state.me?.accountId) return
  selected.value = account
  Object.assign(form, { role: account.role, enabled: account.enabled, reason: '' })
  editError.value = ''
  uncertain.value = false
  submission = null
  dialog.value?.showModal()
}
function dismiss() {
  if (saving.value) return
  const refresh = uncertain.value
  dialog.value?.close()
  selected.value = null
  submission = null
  uncertain.value = false
  if (refresh) void accounts.reload()
}
async function submit() {
  const account = selected.value
  if (!account || account.accountId === state.me?.accountId || !can('accounts.write') || saving.value) return
  if (!changed.value || !form.reason.trim()) return
  if (!submission) {
    const body: Change = { version: account.version, reason: form.reason.trim() }
    if (form.role !== account.role) body.role = form.role
    if (form.enabled !== account.enabled) body.enabled = form.enabled
    submission = { key: crypto.randomUUID(), body }
  }
  editError.value = ''
  saving.value = true
  let refresh = false
  try {
    const saved = await write<Account>(base + '/' + account.accountId, submission.body, submission.key, 'PATCH')
    if (!active) return
    notice.value = saved.username + ' 已更新，原有登录会话已失效。'
    refresh = true
  } catch (cause) {
    if (!active || cause instanceof StaleResponse) return
    if (!(cause instanceof HttpError) || cause.status >= 500 || cause.status === 408) {
      uncertain.value = true
      editError.value = '尚未确认结果，可重试原请求或关闭后查看账号状态。'
    } else if ([403, 404, 409, 422].includes(cause.status)) {
      notice.value = cause.status === 409 ? '账号已变化，请核对最新状态后重新操作。'
        : cause.status === 422 ? '账号变更未生效。请核对角色、状态和原因，小区须保留有效超级管理员。'
        : cause.message
      refresh = true
    } else {
      submission = null
      uncertain.value = false
      editError.value = cause.message
    }
  } finally {
    saving.value = false
  }
  if (refresh && active) {
    uncertain.value = false
    dismiss()
    await accounts.reload()
  }
}
</script>

<template>
  <section class="ops-page">
    <header class="page-toolbar">
      <h1>账号与权限</h1>
      <div class="range-pick" role="group" aria-label="账号权限视图">
        <button v-if="can('accounts.read')" type="button" :aria-pressed="tab === 'accounts'" @click="showAccounts">管理账号</button>
        <button v-if="can('roles.read')" type="button" :aria-pressed="tab === 'roles'" @click="showRoles">角色权限</button>
      </div>
    </header>
    <section v-if="tab === 'accounts' && can('accounts.read')" class="op-panel">
      <ListFilters :applied="applied" fallback="全部管理账号"
        :labels="{ role: roleNames, enabled: { true: '已启用', false: '已停用' } }" @apply="search">
        <label>账号名称<input v-model="filters.q" name="query" type="search" maxlength="120" placeholder="搜索登录名"></label>
        <label>角色<select v-model="filters.role" name="roleFilter"><option value="">全部角色</option>
          <option v-for="code in roleCodes" :key="code" :value="code">{{ roleLabel(code) }}</option></select></label>
        <label>账号状态<select v-model="filters.enabled" name="statusFilter"><option value="">全部状态</option>
          <option value="true">已启用</option><option value="false">已停用</option></select></label>
        <button type="submit" class="op-primary">查询</button>
        <button type="button" class="op-btn phone-reset" @click="resetFilters">重置</button>
      </ListFilters>
      <p v-if="notice" class="op-note" role="status">{{ notice }}</p>
      <div v-if="error" class="op-error" role="alert">{{ error }} <button type="button" class="op-btn" @click="accounts.reload">重试</button></div>
      <p v-else-if="loading" class="op-note" role="status">正在读取管理账号…</p>
      <template v-else>
        <div class="op-table-wrap config-list" tabindex="0" role="region" aria-label="管理账号列表">
          <table class="op-table accounts-table" aria-label="管理账号列表"><thead><tr>
            <th scope="col">登录名</th><th scope="col">角色</th><th scope="col">账号状态</th><th scope="col">操作</th>
          </tr></thead><tbody><tr v-for="row in rows" :key="row.accountId" :data-account-id="row.accountId">
            <td data-label="登录名"><span>{{ row.username }} <small v-if="row.accountId === state.me?.accountId">当前账号</small></span></td>
            <td data-label="角色">{{ roleLabel(row.role) }}</td>
            <td data-label="账号状态"><span class="op-badge" :class="{ off: !row.enabled }">{{ row.enabled ? '已启用' : '已停用' }}</span></td>
            <td data-label="操作"><button v-if="can('accounts.write') && row.accountId !== state.me?.accountId" type="button" class="op-btn" @click="edit(row)">编辑账号</button>
              <span v-else class="op-note">只读</span></td>
          </tr><tr v-if="!rows.length"><td colspan="4">暂无符合条件的管理账号</td></tr></tbody></table>
        </div>
        <nav class="op-pager" aria-label="账号列表分页"><button class="op-btn" :disabled="page <= 1" @click="accounts.prev">上一页</button>
          <span>第 {{ page }} 页</span><button class="op-btn" :disabled="!hasNext" @click="accounts.next">下一页</button></nav>
      </template>
    </section>

    <section v-if="tab === 'roles' && can('roles.read')" class="op-panel">
      <h2>预设角色权限</h2>
      <p v-if="matrix.loading.value" class="op-note" role="status">正在读取角色权限…</p>
      <p v-else-if="matrix.error.value" class="op-error" role="alert">{{ matrix.error.value }}
        <button class="op-btn" @click="matrix.reload">重试</button></p>
      <div v-else class="op-table-wrap" tabindex="0" role="region" aria-label="预设角色权限矩阵">
        <p v-if="presets.length" class="matrix-hint">左右滑动可对照各角色的权限</p>
        <table class="op-table matrix" aria-label="预设角色权限矩阵">
          <thead><tr><th scope="col">权限</th><th v-for="role in presets" :key="role.role" scope="col">{{ role.label }}</th></tr></thead>
          <tbody><tr v-for="key in permissionKeys" :key="key" :data-permission="key">
            <th scope="row">{{ permissionLabels[key] || key }}</th>
            <td v-for="role in presets" :key="role.role" :data-role="role.role">
              <span :class="role.permissions.includes(key) ? 'granted' : 'absent'">{{ role.permissions.includes(key) ? '已授予' : '无权限' }}</span>
            </td>
          </tr></tbody>
        </table>
        <p v-if="!presets.length" class="op-note">暂无预设角色</p>
      </div>
    </section>

    <dialog ref="dialog" class="account-dialog" aria-labelledby="account-heading" @cancel.prevent="dismiss">
      <form v-if="selected" @submit.prevent="submit">
        <header class="page-toolbar"><h2 id="account-heading">编辑账号</h2><button class="op-btn" type="button" :disabled="saving" @click="dismiss">关闭</button></header>
        <p><strong>{{ selected.username }}</strong> · {{ roleLabel(selected.role) }} · {{ selected.enabled ? '已启用' : '已停用' }}</p>
        <div class="account-fields">
          <label>设定角色<select v-model="form.role" name="role" :disabled="uncertain || saving">
            <option v-for="code in roleCodes" :key="code" :value="code">{{ roleLabel(code) }}</option></select></label>
          <label>设定状态<select v-model="form.enabled" name="enabled" :disabled="uncertain || saving">
            <option :value="true">已启用</option><option :value="false">已停用</option></select></label>
          <label>变更原因<textarea v-model="form.reason" name="reason" maxlength="240" rows="3" required :readonly="uncertain || saving"></textarea></label>
        </div>
        <p class="op-note">变更后，该账号需重新登录。停用期间无法登录。</p>
        <p v-if="editError" class="op-error" role="alert">{{ editError }}</p>
        <button class="op-primary" :disabled="saving || !changed || !form.reason.trim()">{{ saving ? '提交中…' : uncertain ? '重试原请求' : '确认变更' }}</button>
      </form>
    </dialog>
  </section>
</template>

<style scoped>
@media (min-width: 961px) { .accounts-table { min-width: 420px } }
.accounts-table td { overflow-wrap: anywhere }
.accounts-table small { margin-left: 4px; color: var(--muted) }
.op-badge.off { background: #f2eeeb; color: #75564a }
.matrix { min-width: 400px }
.matrix-hint { display: none }
@media (max-width: 960px) {
  .matrix th:first-child { position: sticky; left: 0; z-index: 1; box-shadow: 1px 0 var(--line); max-width: 9em; white-space: normal; overflow-wrap: anywhere }
}
@media (max-width: 457px) {
  .matrix-hint { display: block; position: sticky; left: 0; margin: 0 0 8px; color: var(--muted); font-size: 13px }
}
.matrix th[scope="row"] { background: white; color: var(--fg); font-weight: 500 }
.granted { color: var(--pine); font-weight: 600 }
.absent { color: var(--muted) }
.account-dialog { width: min(440px, calc(100% - 28px)); max-height: 86dvh; padding: 22px; color: inherit; border: 1px solid var(--line); border-radius: 12px }
.account-dialog::backdrop { background: #172d2659 }
.account-dialog h2 { margin: 0; font-size: 21px }
.account-fields, .account-fields label { display: grid; gap: 5px }
.account-fields { gap: 12px }
.account-fields label { font-weight: 600; font-size: 13px }
.account-fields textarea { font-weight: 400; resize: vertical }
</style>
