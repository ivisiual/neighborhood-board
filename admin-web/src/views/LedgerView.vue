<script setup lang="ts">
import { computed, watch } from 'vue'
import { RouterLink, useRoute, useRouter } from 'vue-router'
import MetricScroller from '../components/MetricScroller.vue'
import RangePicker from '../components/RangePicker.vue'
import { formatCount, sourceLabel } from '../metrics/format'
import { columns, ledgerCsv, useOrderLedger, yuan } from '../metrics/ledger'
import { customRange, periodLabel, shanghaiClock, shiftDay, type RangeSelection } from '../metrics/range'
import type { OrderSource } from '../metrics/window'
import { can } from '../session/session'

const route = useRoute()
const router = useRouter()
const { result, loading, error, load } = useOrderLedger()
const selection = computed<RangeSelection>(() => {
  const { from, through, days } = route.query
  if (typeof from === 'string' && typeof through === 'string') {
    try { return customRange(from, through) } catch { return 7 }
  }
  return days === '30' ? 30 : 7
})
const source = computed<OrderSource>(() => {
  const value = route.query.source
  return value === 'agent' || value === 'manual' ? value : ''
})
const period = computed(() => {
  const r = result.value?.report
  return r ? periodLabel(r.from, r.to, r.asOf) : ''
})
const rows = computed(() => result.value?.report.daily.slice().reverse() ?? [])

function refresh() { void load(selection.value, source.value) }
watch(() => route.fullPath, () => {
  if (route.name === 'ledger') refresh()
}, { immediate:true })

// Keep the selected window in history when opening a day and going back.
function select(range: RangeSelection, origin: OrderSource) {
  const query: Record<string, string> = {}
  if (origin) query.source = origin
  if (typeof range !== 'number') {
    query.from = range.from
    query.through = shiftDay(range.to, -1)
  } else if (range === 30) query.days = '30'
  const target = { name:'ledger', query }
  if (router.resolve(target).fullPath === route.fullPath) refresh()
  else void router.replace(target)
}

function download() {
  if (!result.value || !can('orders.read')) return
  const { report, source } = result.value
  const file = new Blob([ledgerCsv(report, source)], { type:'text/csv;charset=utf-8' })
  const link = document.createElement('a')
  link.href = URL.createObjectURL(file)
  link.download = '订单对账本-' + (sourceLabel(source) || '全部来源') + '-' + report.from + '-' + shiftDay(report.to, -1) + '.csv'
  link.click()
  setTimeout(() => URL.revokeObjectURL(link.href), 1000)
}
</script>

<template>
  <section class="ops-page ledger">
    <header class="page-toolbar metrics-toolbar">
      <h1>订单对账本</h1>
      <RangePicker :selection="selection" :displayed="result?.report ?? null" :source="source"
        @select="select($event, source)" @source="select(selection, $event)" />
    </header>
    <section v-if="error" class="dash-state" role="alert">
      <p>{{ error }}</p>
      <button type="button" @click="refresh">重试</button>
    </section>
    <div v-else-if="loading || !result" class="dash-state" role="status">正在核对订单…</div>
    <div v-else id="order-ledger" :data-from="result.report.from" :data-to="result.report.to" :data-order-source="result.source">
      <div class="ledger-actions">
        <p class="dash-period ledger-period">{{ period }} <span>· {{ sourceLabel(result.source) || '全部来源' }}</span></p>
        <p class="dash-period ledger-mobile-period">
          {{ result.report.from }} 至 {{ shiftDay(result.report.to, -1) }}
          <time :datetime="result.report.asOf">北京时间 {{ shanghaiClock(result.report.asOf) }} 更新</time>
        </p>
        <div class="op-actions">
          <button type="button" class="op-btn" @click="refresh">刷新</button>
          <button type="button" class="op-primary" @click="download">导出 CSV</button>
        </div>
      </div>
      <div class="dash-kpis" aria-label="所选时段合计">
        <div v-for="column in columns" :key="column.key" class="dash-kpi">
          <dl>
            <dt>{{ column.label }}金额</dt>
            <dd>¥{{ yuan(result.total[column.key].fen) }}</dd>
          </dl>
          <span class="dash-note">{{ formatCount(result.total[column.key].orders) }} 单 · {{ formatCount(result.total[column.key].qty) }} 份</span>
        </div>
      </div>
      <p class="basis">按北京时间的下单日归集。全部下单包含已交接、待交接和已取消订单。金额取自订单，实际收款需另行核对。</p>
      <section class="dash-card">
        <div class="dash-head">
          <h2>每日对账</h2>
          <span class="dash-note">金额单位为元 · 点击日期查看当天订单</span>
        </div>
        <p v-if="!result.total.submitted.orders" class="dash-note" role="status">所选区间和来源暂无订单。</p>
        <MetricScroller label="每日订单金额、单量及份数" :groups="['全部 / 已交接', '待交接 / 已取消']">
          <table>
            <thead>
              <tr>
                <th scope="col">下单日期</th>
                <th v-for="column in columns" :key="column.key" scope="col">{{ column.label }}</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="row in rows" :key="row.day">
                <th scope="row">
                  <RouterLink :to="{ name:'orders', query:{ day:row.day, source:result.source || undefined } }"
                    :aria-label="'查看 ' + row.day + ' 的全部订单状态'">{{ row.day }} <span aria-hidden="true">›</span></RouterLink>
                </th>
                <td v-for="column in columns" :key="column.key" :class="{ zero:!row[column.key].orders }">
                  {{ yuan(row[column.key].fen) }}
                  <small>{{ formatCount(row[column.key].orders) }} 单 · {{ formatCount(row[column.key].qty) }} 份</small>
                </td>
              </tr>
            </tbody>
            <tfoot>
              <tr>
                <th scope="row">合计</th>
                <td v-for="column in columns" :key="column.key">
                  {{ yuan(result.total[column.key].fen) }}
                  <small>{{ formatCount(result.total[column.key].orders) }} 单 · {{ formatCount(result.total[column.key].qty) }} 份</small>
                </td>
              </tr>
            </tfoot>
          </table>
        </MetricScroller>
      </section>
    </div>
  </section>
</template>

<style scoped>
.ledger .page-toolbar, .ledger-actions { display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: 10px }
.ledger .page-toolbar { margin-bottom: 12px }
.ledger-actions p, .ledger h2 { margin: 0 }
.ledger-actions .dash-period span { white-space: nowrap }
.ledger-mobile-period { display: none }
.ledger .dash-kpi dd { font-size: clamp(20px, 2vw, 32px); overflow-wrap: anywhere }
.ledger .dash-kpi { min-height: 114px }
.ledger .dash-kpi:last-child dt::before { background: #b5725e }
.ledger .dash-note, .basis, .ledger .dash-period { font-size: 13px }
.basis { line-height: 1.6; color: #536659; margin: 12px 0 18px }
.ledger h2 { font-size: 18px }
.ledger .dash-head { align-items: center }
.ledger :deep(.dash-table-scroll) { max-height: 60vh }
.ledger table { min-width: 520px; font-size: 14px; border-collapse: separate; border-spacing: 0 }
.ledger :is(th,td) { text-align: right; padding: 10px 12px; font-weight: 550 }
.ledger thead th { background: #f1f5ef; font-size: 13px; z-index: 1 }
.ledger th:first-child { text-align: left; position: sticky; left: 0 }
.ledger tbody th { top: auto }
.ledger thead th:first-child, .ledger tfoot th:first-child { z-index: 2 }
.ledger tbody tr:hover :is(th,td) { background: #f8faf5 }
.ledger td.zero, .ledger td small { color: #637269 }
.ledger td small { display: block; font-size: 12px; font-weight: 400 }
.ledger tfoot :is(th,td) { position: sticky; top: auto; bottom: 0; background: #edf3ea; border-bottom: 0; font-weight: 700 }
.ledger th a { display: inline-block; color: var(--pine); padding-block: 8px; font-weight: 650 }
.ledger th a:hover { text-decoration: underline }
@media (max-width: 600px) {
  .metric-scroller { --date-width: 100px }
  .ledger-actions { display: grid; grid-template-columns: minmax(0, 1fr) auto; gap: 6px }
  .ledger-actions .op-actions { gap: 6px }
  .ledger-actions button { padding-inline: 9px; font-size: 13px }
  .ledger .dash-period { font-size: 12px }
  .ledger .dash-period time { display: block }
  .ledger-period { display: none }
  .ledger-mobile-period { display: block }
  .ledger .basis { font-size: 12px; margin: 10px 0 14px }
  .ledger .dash-head { gap: 4px 8px }
  .ledger .dash-note { font-size: 12px }
  .ledger :is(th,td) { padding: 8px 4px; font-size: 13px }
  .ledger th a { font-size: 12px }
  .ledger .dash-kpi { min-height: 96px }
}
@media (max-width: 350px) {
  .ledger-actions { display: flex }
  .ledger-actions .op-actions { width: 100% }
  .ledger-actions button { flex: 1 }
}
</style>
