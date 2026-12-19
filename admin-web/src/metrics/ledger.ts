import { onScopeDispose, ref, shallowRef } from 'vue'
import { currentEpoch, StaleResponse } from '../api/client'
import { HttpError, read } from '../operations/client'
import { can } from '../session/session'
import { sourceLabel } from './format'
import { customRange, rangeFor, shiftDay, type DateRange, type RangeSelection } from './range'
import { isCurrentRequest, metricsQuery, type OrderSource } from './window'

export const columns = [
  { key: 'submitted', label: '全部下单' },
  { key: 'completed', label: '已交接' },
  { key: 'pending', label: '待交接' },
  { key: 'cancelled', label: '已取消' },
] as const
type Totals = Record<typeof columns[number]['key'], { orders: number; qty: number; fen: number }>
export interface OrderLedger extends DateRange {
  timezone: 'Asia/Shanghai'
  asOf: string
  daily: (Totals & { day: string })[]
}

// Keep integer cents throughout, including conversion of large totals for CSV.
export function yuan(fen: number): string {
  return Math.floor(fen / 100) + '.' + String(fen % 100).padStart(2, '0')
}

export function ledgerTotals(report: OrderLedger): Totals {
  const { from, to, daily } = report
  if (report.timezone !== 'Asia/Shanghai' || !Number.isFinite(Date.parse(report.asOf)) ||
      !Array.isArray(daily) || daily.length < 1 || daily.length > 366 ||
      !/^\d{4}-\d{2}-\d{2}$/.test(from) || shiftDay(from, 0) !== from || shiftDay(from, daily.length) !== to)
    throw Error('对账区间无效')
  const empty = () => ({ orders: 0, qty: 0, fen: 0 })
  const total = { submitted: empty(), completed: empty(), cancelled: empty(), pending: empty() }
  for (const [i, row] of daily.entries()) {
    if (row.day !== shiftDay(from, i)) throw Error('对账日期不连续')
    for (const field of ['orders', 'qty', 'fen'] as const) {
      for (const { key } of columns) {
        const value = row[key][field]
        if (!Number.isSafeInteger(value) || value < 0 || !Number.isSafeInteger(total[key][field] + value))
          throw Error('对账数据超出精确计算范围')
        total[key][field] += value
      }
      if (row.submitted[field] !== row.completed[field] + row.pending[field] + row.cancelled[field])
        throw Error('对账分项与下单合计不一致')
    }
  }
  return total
}

export function ledgerCsv(report: OrderLedger, source: OrderSource): string {
  const total = ledgerTotals(report)
  // Only calendar dates, known labels and checked numeric fields reach the file.
  const label = source === 'agent' || source === 'manual' ? sourceLabel(source) : '全部来源'
  const header = ['下单日期', '订单来源', ...columns.flatMap(c => [c.label + '单量', c.label + '份数', c.label + '金额（元）'])]
  const line = (day: string, row: Totals) => [day, label, ...columns.flatMap(({ key }) =>
    [row[key].orders, row[key].qty, yuan(row[key].fen)])].join(',')
  return '\uFEFF' + [header.join(','), ...report.daily.map(row => line(row.day, row)), line('合计', total)].join('\r\n') + '\r\n'
}

export function orderFilters(day: unknown, source: unknown) {
  if (typeof day === 'string' && (source === undefined || source === '' || source === 'agent' || source === 'manual')) {
    try {
      customRange(day, day)
      return { from:day, through:day, status:'', source:source ?? '' }
    } catch { /* An invalid link uses the regular fulfillment defaults. */ }
  }
  return { from:'', through:'', status:'SUBMITTED', source:'' }
}

export function useOrderLedger() {
  const result = shallowRef<{ report: OrderLedger; total: Totals; source: OrderSource } | null>(null)
  const loading = ref(false)
  const error = ref('')
  let sequence = 0
  onScopeDispose(() => { sequence++ })

  async function load(selection: RangeSelection, source: OrderSource) {
    const id = ++sequence
    const epoch = currentEpoch()
    const current = () => isCurrentRequest(epoch, id, currentEpoch(), sequence)
    const fetchReport = (range?: DateRange) => read<OrderLedger>('/api/v1/admin/metrics/order-ledger' + metricsQuery(range, source))
    result.value = null
    error.value = ''
    loading.value = true
    try {
      if (!can('orders.read')) throw new HttpError(403, '', '缺少订单查看权限。')
      // A preset follows the server clock, even if the browser is in another timezone.
      let report = await fetchReport(typeof selection === 'number' ? undefined : selection)
      if (!current()) return
      const range = typeof selection === 'number' ? rangeFor(report.asOf, selection) : selection
      if (typeof selection === 'number' && (report.from !== range.from || report.to !== range.to)) {
        report = await fetchReport(range)
        if (!current()) return
      }
      if (report.from !== range.from || report.to !== range.to) throw Error('对账区间不一致')
      result.value = { report, total:ledgerTotals(report), source }
    } catch (cause) {
      if (cause instanceof StaleResponse || !current()) return
      error.value = cause instanceof HttpError && cause.status === 403
        ? '缺少订单查看权限。' : '无法读取完整的对账数据，请重试。'
    } finally {
      if (id === sequence) loading.value = false
    }
  }
  return { result, loading, error, load }
}
