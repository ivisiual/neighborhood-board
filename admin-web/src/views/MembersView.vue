<script setup lang="ts">
import ListFilters from '../components/ListFilters.vue'
import { computed, onBeforeUnmount, onMounted, ref, shallowRef } from 'vue'
import { StaleResponse } from '../api/client'
import { can } from '../session/session'
import { HttpError, read, useCursorList, write } from '../operations/client'

const statusLabels = { pending: '待审核', approved: '已通过', rejected: '已拒绝', revoked: '已撤权' }
const decisionLabels = { approve: '通过申请', reject: '拒绝申请', revoke: '撤销资格' }
type MemberStatus = keyof typeof statusLabels
type Decision = keyof typeof decisionLabels
interface Member {
  memberId: string
  nickname: string
  building: string | null
  status: MemberStatus
  source: 'direct' | 'invite'
  createdAt: string
  version: number
}

const base = '/api/v1/admin/members'
const { rows, applied, page, hasNext, loading, forbidden, error, search, next, prev, reload } = useCursorList<Member>(base)
const status = ref<MemberStatus | ''>('pending')
const query = ref('')
const notice = ref('')
const panel = ref<HTMLDialogElement | null>(null)
const detail = shallowRef<Member | null>(null)
const selected = ref('')
const decision = ref<Decision | null>(null)
const reason = ref('')
const detailError = ref('')
const detailLoading = ref(false)
const retryDetail = ref(false)
const sending = ref(false)
const uncertain = ref(false)
let submission: { key: string, body: { decision: Decision, version: number, reason?: string } } | null = null
let selection = 0

const clock = new Intl.DateTimeFormat('zh-CN', {
  timeZone: 'Asia/Shanghai', year: 'numeric', month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit', hour12: false,
})
function timestamp(value: string) { return clock.format(new Date(value)) }
function sourceLabel(source: Member['source']) { return source === 'invite' ? '邀请入区' : '主动申请' }
function actions(state: MemberStatus): Decision[] {
  if (!can('members.review')) return []
  if (state === 'pending') return ['approve', 'reject']
  return state === 'approved' ? ['revoke'] : []
}
const needsReason = computed(() => decision.value === 'reject' || decision.value === 'revoke')

function applyFilters() {
  notice.value = ''
  return search({ q: query.value.trim(), status: status.value })
}
function resetFilters() {
  query.value = ''
  status.value = ''
  void applyFilters()
}
onMounted(applyFilters)
onBeforeUnmount(() => { selection++ })

function resetPanel() {
  selection++
  detail.value = null
  selected.value = ''
  detailError.value = ''
  detailLoading.value = false
  retryDetail.value = false
  decision.value = null
  reason.value = ''
  submission = null
  uncertain.value = false
}
function closePanel() {
  if (sending.value) return
  const refresh = uncertain.value
  panel.value?.close()
  resetPanel()
  if (refresh) void reload()
}

async function openMember(memberId: string, action: Decision | null = null) {
  resetPanel()
  const ticket = selection
  selected.value = memberId
  detailLoading.value = true
  if (!panel.value?.open) panel.value?.showModal()
  try {
    const current = await read<Member>(base + '/' + encodeURIComponent(memberId))
    if (ticket !== selection) return
    detail.value = current
    if (action && actions(current.status).includes(action)) decision.value = action
    else if (action) {
      detailError.value = '申请状态已变化，请按最新状态重新核对。'
      void reload()
    }
  } catch (err) {
    if (ticket !== selection || err instanceof StaleResponse) return
    const missing = err instanceof HttpError && err.status === 404
    const denied = err instanceof HttpError && err.status === 403
    retryDetail.value = !missing && !denied
    detailError.value = missing ? '该申请已不存在。' : denied ? '缺少查看住户的权限。' : '无法读取住户详情，请重试。'
    if (missing || denied) void reload()
  } finally {
    if (ticket === selection) detailLoading.value = false
  }
}

async function confirmReview() {
  const current = detail.value
  const action = decision.value
  if (sending.value || !current || !action || !actions(current.status).includes(action)) return
  if (needsReason.value && !reason.value.trim()) {
    detailError.value = '请填写处理原因。'
    return
  }
  if (!submission) submission = {
    key: crypto.randomUUID(),
    body: { version: current.version, decision: action, ...(needsReason.value ? { reason: reason.value.trim() } : {}) },
  }
  const ticket = selection
  detailError.value = ''
  sending.value = true
  try {
    const saved = await write<Member>(base + '/' + encodeURIComponent(current.memberId) + '/review', submission.body, submission.key)
    if (ticket !== selection) return
    notice.value = saved.nickname + ' · ' + statusLabels[saved.status]
    panel.value?.close()
    resetPanel()
    await reload()
  } catch (err) {
    if (ticket !== selection || err instanceof StaleResponse) return
    if (!(err instanceof HttpError) || err.status >= 500) {
      uncertain.value = true
      detailError.value = '提交结果尚未确认。可重试本次操作，或关闭后查看最新状态。'
      return
    }
    submission = null
    uncertain.value = false
    if (err.status === 409 || err.status === 404 || err.status === 403) {
      notice.value = err.status === 409 ? '住户记录已更新，请重新查看后再操作。'
        : err.status === 404 ? '该住户记录已不存在。' : '当前账号无法执行此次审核，请核对权限。'
      panel.value?.close()
      resetPanel()
      await reload()
    } else {
      detailError.value = err.status === 422 ? '提交未通过校验，请核对操作和原因。' : err.message
    }
  } finally {
    sending.value = false
  }
}
</script>

<template>
  <section class="ops-page">
    <div class="page-toolbar"><h1 tabindex="-1">住户审核</h1></div>
    <section class="dash-card op-panel" aria-label="入区申请">
      <ListFilters :applied="applied" fallback="全部住户"
        :labels="{ status: statusLabels }" @apply="applyFilters">
        <label>住户昵称<input v-model="query" type="search" maxlength="120" placeholder="搜索昵称" /></label>
        <label>申请状态<select v-model="status">
          <option value="">全部状态</option>
          <option v-for="(label, value) in statusLabels" :key="value" :value="value">{{ label }}</option>
        </select></label>
        <button class="op-btn" type="submit">查询</button>
        <button type="button" class="op-btn phone-reset" @click="resetFilters">重置</button>
      </ListFilters>
      <p v-if="notice" class="op-note" role="status">{{ notice }}</p>
      <p v-if="forbidden" class="op-error" role="alert">缺少查看住户的权限。</p>
      <div v-else-if="error" class="op-error" role="alert">{{ error }} <button type="button" class="op-btn" @click="reload">重试</button></div>
      <p v-else-if="loading" class="op-note" role="status">正在读取住户申请…</p>
      <template v-else>
        <p v-if="!rows.length" class="op-note" role="status">暂无符合条件的住户申请</p>
        <div v-else class="op-table-wrap config-list" tabindex="0" role="region" aria-label="住户审核列表">
          <table class="op-table members-table" aria-label="住户审核列表">
            <thead><tr><th>昵称</th><th>申请状态</th><th>入区来源</th><th>申请时间</th><th>操作</th></tr></thead>
            <tbody>
              <tr v-for="member in rows" :key="member.memberId" :data-row-id="member.memberId">
                <td>{{ member.nickname }}</td>
                <td data-label="申请状态"><span class="op-badge" :data-state="member.status">{{ statusLabels[member.status] }}</span></td>
                <td data-label="入区来源">{{ sourceLabel(member.source) }}</td>
                <td data-label="申请时间">{{ timestamp(member.createdAt) }}</td>
                <td><div class="op-actions">
                  <button class="op-btn" type="button" @click="openMember(member.memberId)">查看</button>
                  <button v-for="action in actions(member.status)" :key="action" class="op-btn" :data-decision="action" type="button" @click="openMember(member.memberId, action)">{{ decisionLabels[action] }}</button>
                </div></td>
              </tr>
            </tbody>
          </table>
        </div>
        <div class="op-pager"><button type="button" class="op-btn" :disabled="page <= 1" @click="prev">上一页</button>
          <span>第 {{ page }} 页</span><button type="button" class="op-btn" :disabled="!hasNext" @click="next">下一页</button></div>
      </template>
    </section>
    <dialog ref="panel" data-testid="member-dialog" class="member-dialog" aria-labelledby="member-heading" @cancel.prevent="closePanel">
      <div class="member-head"><h2 id="member-heading">{{ decision ? decisionLabels[decision] : '住户详情' }}</h2>
        <button type="button" class="op-btn" :disabled="sending" @click="closePanel">关闭</button></div>
      <p v-if="detailLoading" class="op-note" role="status">正在读取住户详情…</p>
      <dl v-if="detail" class="op-details">
        <div><dt>住户昵称</dt><dd>{{ detail.nickname }}</dd></div>
        <div><dt>当前状态</dt><dd>{{ statusLabels[detail.status] }}</dd></div>
        <div><dt>楼栋</dt><dd>{{ detail.building || '未提供' }}</dd></div>
        <div><dt>入区来源</dt><dd>{{ sourceLabel(detail.source) }}</dd></div>
        <div><dt>申请时间</dt><dd>{{ timestamp(detail.createdAt) }}</dd></div>
        <div><dt>住户编号</dt><dd>{{ detail.memberId }}</dd></div>
      </dl>
      <p v-if="detailError" class="op-error" role="alert">{{ detailError }}</p>
      <button v-if="retryDetail" type="button" class="op-btn" @click="openMember(selected)">重新读取</button>
      <template v-if="detail">
        <form v-if="decision" @submit.prevent="confirmReview">
          <p v-if="decision === 'revoke'" class="op-note">撤销后，该住户将失去小区访问资格，历史订单保留。</p>
          <p v-else-if="decision === 'approve'" class="op-note">通过后，该住户可以进入小区并使用住户功能。</p>
          <label v-if="needsReason" class="member-reason">处理原因
            <textarea v-model="reason" required maxlength="240" rows="3" :readonly="uncertain || sending" placeholder="请填写原因（最多 240 字）" />
          </label>
          <button data-testid="confirm-review" class="op-btn" :class="decision === 'approve' ? 'op-primary' : 'op-danger'" type="submit" :disabled="sending || (needsReason && !reason.trim())">
            {{ sending ? '提交中…' : uncertain ? '重试本次操作' : '确认' + decisionLabels[decision] }}
          </button>
        </form>
        <div v-else class="op-actions">
          <button v-for="action in actions(detail.status)" :key="action" type="button" class="op-btn" @click="decision = action">{{ decisionLabels[action] }}</button>
        </div>
      </template>
    </dialog>
  </section>
</template>

<style scoped>
.member-dialog { width: min(480px, calc(100% - 28px)); max-height: 85dvh; padding: 22px; border: 1px solid var(--line); border-radius: 12px; color: inherit; background: #fff; }
.member-dialog::backdrop { background: #172d2659; }
.member-head { display: flex; align-items: center; justify-content: space-between; gap: 12px; }
.member-head h2 { margin: 0; font-size: 20px; }
.member-reason { display: grid; gap: 6px; margin: 14px 0; font-weight: 650; font-size: 14px; }
.member-reason textarea { resize: vertical; border: 1px solid var(--line); border-radius: 6px; padding: 8px; font: inherit; font-weight: 400; }
</style>
