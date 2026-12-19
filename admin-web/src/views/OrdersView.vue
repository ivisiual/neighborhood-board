<script setup lang="ts">
import ListFilters from '../components/ListFilters.vue'
import { onBeforeUnmount, reactive, ref, shallowRef, watch } from 'vue'
import { useRoute } from 'vue-router'
import { StaleResponse } from '../api/client'
import { sourceLabel } from '../metrics/format'
import { orderFilters } from '../metrics/ledger'
import { isFutureShanghaiDay, shanghaiClock, shanghaiDay, shiftDay } from '../metrics/range'
import { HttpError, read, useCursorList, write } from '../operations/client'
import { can } from '../session/session'

const statusLabels = { SUBMITTED: '待交接', COMPLETED: '已交接', CANCELLED: '已取消' }
const actorLabels = { buyer: '下单住户', seller: '发布住户', admin: '社区管理员' }
interface Order {
  orderId: string
  title: string
  status: keyof typeof statusLabels
  qty: number
  totalFen: number
  unitPriceFen: number
  slot: string
  serviceDate: string
  pickupNote: string
  source: string
  createdAt: string
  version: number
}
interface OrderDetail extends Order {
  history: { status: Order['status'], at: string, actorKind: keyof typeof actorLabels }[]
}

const base = '/api/v1/admin/orders'
const { rows, applied, page, hasNext, loading, error, search, reload, next, prev } = useCursorList<Order>(base)
const route = useRoute()
const filters = reactive({ term: '', ...orderFilters(undefined, undefined) })
const validation = ref('')
const notice = ref('')
const dialog = ref<HTMLDialogElement | null>(null)
const detail = shallowRef<OrderDetail | null>(null)
const detailLoading = ref(false)
const detailError = ref('')
const selectedId = ref('')
const confirming = ref(false)
const sending = ref(false)
const uncertain = ref(false)
let requestKey = ''
let selection = 0
const currency = new Intl.NumberFormat('zh-CN', { style: 'currency', currency: 'CNY' })

function time(value: string) { return shanghaiDay(value) + ' ' + shanghaiClock(value) }
function slotLabel(slot: string) { return ({ lunch: '午餐', dinner: '晚餐' })[slot] ?? slot }

function query() {
  validation.value = ''
  const { term, status, source, from, through } = filters
  if (Boolean(from) !== Boolean(through) || (from && (through < from || through > shiftDay(from, 365)))) {
    validation.value = '请选择完整的起止日期，最多可查 366 天。'
    return
  }
  const key = /^[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}$/i.test(term.trim()) ? 'orderId' : 'q'
  notice.value = ''
  return search({ [key]: term.trim(), status, source, from, to: through ? shiftDay(through, 1) : '' })
}

function resetFilters() {
  Object.assign(filters, { term: '', status: '', source: '', from: '', through: '' })
  void query()
}

function close() {
  if (sending.value) return
  selection++
  dialog.value?.close()
  detail.value = null
  selectedId.value = ''
  if (uncertain.value) void reload()
  uncertain.value = false
  confirming.value = false
  requestKey = ''
}

async function openOrder(id: string, ask = false) {
  const ticket = ++selection
  selectedId.value = id
  detail.value = null
  detailError.value = ''
  confirming.value = false
  uncertain.value = false
  requestKey = ''
  detailLoading.value = true
  if (!dialog.value?.open) dialog.value?.showModal()
  try {
    const current = await read<OrderDetail>(base + '/' + id)
    if (ticket !== selection) return
    detail.value = current
    confirming.value = ask && current.status === 'SUBMITTED' && can('orders.complete')
    if (ask && !confirming.value) {
      detailError.value = '订单状态已变化，请核对最新记录。'
      void reload()
    }
  } catch (cause) {
    if (ticket !== selection || cause instanceof StaleResponse) return
    detailError.value = cause instanceof HttpError ? cause.message : '订单详情读取失败，请重试。'
  } finally {
    if (ticket === selection) detailLoading.value = false
  }
}

async function complete() {
  const current = detail.value
  if (sending.value || !confirming.value || !current || current.status !== 'SUBMITTED' || !can('orders.complete')) return
  const ticket = selection
  sending.value = true
  detailError.value = ''
  if (!requestKey) requestKey = crypto.randomUUID()
  try {
    await write<Order>(base + '/' + current.orderId + '/complete', { version: current.version }, requestKey)
    if (ticket !== selection) return
    notice.value = current.title + ' · 已登记交接'
    await Promise.all([reload(), openOrder(current.orderId)])
  } catch (cause) {
    if (ticket !== selection || cause instanceof StaleResponse) return
    if (!(cause instanceof HttpError) || cause.status >= 500) {
      uncertain.value = true
      detailError.value = '交接结果尚未确认，可重试本次操作或关闭后重新查询。'
    } else {
      confirming.value = false
      uncertain.value = false
      requestKey = ''
      const message = cause.status === 409 ? '订单已变化，请核对最新状态后再操作。' : cause.message
      await Promise.all([reload(), openOrder(current.orderId)])
      detailError.value = [message, detailError.value].filter(Boolean).join(' ')
    }
  } finally {
    sending.value = false
  }
}

watch(() => route.fullPath, () => {
  if (route.name !== 'orders') return
  Object.assign(filters, { term:'' }, orderFilters(route.query.day, route.query.source))
  void query()
}, { immediate: true })
onBeforeUnmount(() => { selection++ })
</script>

<template>
  <section class="ops-page">
    <header class="page-toolbar"><h1>订单履约</h1></header>
    <section class="op-panel">
      <ListFilters :applied="applied" fallback="全部订单"
        :labels="{ status: statusLabels, source: { manual: '手动下单', agent: '智能下单' } }" @apply="query">
        <label>订单号或菜品<input v-model="filters.term" type="search" maxlength="120" placeholder="完整订单号或菜名"></label>
        <label>订单状态<select id="order-status" v-model="filters.status">
          <option value="">全部状态</option><option v-for="(label, key) in statusLabels" :key="key" :value="key">{{ label }}</option>
        </select></label>
        <label>下单来源<select v-model="filters.source"><option value="">全部来源</option><option value="manual">手动下单</option><option value="agent">智能下单</option></select></label>
        <label>提交起日<input v-model="filters.from" type="date" :max="filters.through || undefined"></label>
        <label>提交止日<input v-model="filters.through" type="date" :min="filters.from || undefined"></label>
        <button class="op-btn op-primary" type="submit">查询</button>
        <button type="button" class="op-btn phone-reset" @click="resetFilters">重置</button>
      </ListFilters>
      <p v-if="validation" class="op-error" role="alert">{{ validation }}</p>
      <p v-if="notice" class="op-note" role="status">{{ notice }}</p>
      <p v-if="loading" class="op-note" role="status">正在读取订单…</p>
      <p v-else-if="error" class="op-error" role="alert">{{ error }} <button class="op-btn" @click="reload">重试</button></p>
      <template v-else>
        <p v-if="!rows.length" class="op-note" role="status">暂无符合条件的订单</p>
        <div v-else class="op-table-wrap config-list" role="region" tabindex="0" aria-label="订单列表">
          <table class="op-table orders-table"><thead><tr><th>菜品</th><th>供餐日期</th><th>份数 / 金额</th><th>下单来源</th><th>状态</th><th>操作</th></tr></thead>
            <tbody><tr v-for="row in rows" :key="row.orderId" :data-id="row.orderId">
              <td>{{ row.title }}</td>
              <td data-label="供餐日期">{{ row.serviceDate }} · {{ slotLabel(row.slot) }}</td>
              <td data-label="份数 / 金额">{{ row.qty }} 份 · {{ currency.format(row.totalFen / 100) }}</td>
              <td data-label="下单来源">{{ sourceLabel(row.source) }}</td>
              <td data-label="状态"><span class="op-badge" :data-state="row.status">{{ statusLabels[row.status] }}</span></td>
              <td><div class="op-actions">
                <button class="op-btn" @click="openOrder(row.orderId)">详情</button>
                <button v-if="row.status === 'SUBMITTED' && can('orders.complete')" class="op-btn handover" @click="openOrder(row.orderId, true)">确认交接</button>
              </div></td>
            </tr></tbody>
          </table>
        </div>
        <div class="op-pager">
          <button class="op-btn" :disabled="page <= 1" @click="prev">上一页</button><span>第 {{ page }} 页</span>
          <button class="op-btn" :disabled="!hasNext" @click="next">下一页</button>
        </div>
      </template>
    </section>
    <dialog ref="dialog" class="order-dialog" aria-labelledby="order-heading" @cancel.prevent="close">
      <header class="page-toolbar"><h2 id="order-heading">{{ confirming ? '确认订单交接' : '订单详情' }}</h2><button class="op-btn" :disabled="sending" @click="close">关闭</button></header>
      <p v-if="detailLoading" role="status">正在读取订单详情…</p>
      <p v-if="detailError" class="op-error" role="alert">{{ detailError }}</p>
      <button v-if="!detail && !detailLoading" class="op-btn" @click="openOrder(selectedId)">重新读取</button>
      <template v-if="detail">
        <strong>{{ detail.title }}</strong> <span class="op-badge">{{ statusLabels[detail.status] }}</span>
        <dl><dt>订单号</dt><dd>{{ detail.orderId }}</dd><dt>提交时间</dt><dd>{{ time(detail.createdAt) }}</dd>
          <dt>供餐日期</dt><dd>{{ detail.serviceDate }} · {{ slotLabel(detail.slot) }}</dd>
          <dt>单价与份数</dt><dd>{{ currency.format(detail.unitPriceFen / 100) }} × {{ detail.qty }} 份</dd>
          <dt>订单金额</dt><dd>{{ currency.format(detail.totalFen / 100) }}</dd>
          <dt>取餐约定</dt><dd>{{ detail.pickupNote || '未填写' }}</dd><dt>下单来源</dt><dd>{{ sourceLabel(detail.source) }}</dd></dl>
        <h3>履约记录</h3><ol><li v-for="(event, index) in detail.history" :key="index">{{ time(event.at) }} · {{ actorLabels[event.actorKind] }} · {{ statusLabels[event.status] }}</li></ol>
        <form v-if="confirming" id="order-confirm" @submit.prevent="complete">
          <p v-if="isFutureShanghaiDay(detail.serviceDate)" class="early-handover" role="alert">
            <strong>尚未到供应日</strong> · {{ detail.serviceDate }} {{ slotLabel(detail.slot) }}<br>
            请核对餐食和份数，确认已实际交接给住户后再登记。
          </p>
          <p v-else>请核对餐食和份数，确认已向住户完成交接。</p>
          <button class="op-primary" :disabled="sending">{{ sending ? '提交中…' : uncertain ? '重试本次操作' : '确认完成交接' }}</button>
        </form>
        <button v-else-if="detail.status === 'SUBMITTED' && can('orders.complete')" class="op-btn" @click="confirming = true">确认交接</button>
      </template>
    </dialog>
  </section>
</template>

<style scoped>
@media (max-width: 600px) {
  .op-filters > label:first-child { flex-basis: 100% }
  .op-filters > button { flex: 1 }
}
.order-dialog { width: min(500px, calc(100% - 28px)); max-height: 85dvh; padding: 22px; color: inherit; border: 1px solid var(--line); border-radius: 12px }
.order-dialog::backdrop { background: #172d2659 }
.order-dialog h2, .order-dialog h3 { margin: 0 }
.order-dialog dl { display: grid; grid-template-columns: auto 1fr; gap: 8px 16px }
.order-dialog dt { color: var(--muted) }
.order-dialog dd { margin: 0; overflow-wrap: anywhere }
.order-dialog ol { padding-inline-start: 1.3em }
.early-handover { padding: 10px 12px; border-left: 3px solid #b76820; border-radius: 4px; background: #fff5e5; color: #823f12 }
@media (min-width: 961px) {
  .orders-table { min-width: 570px }
}
</style>
