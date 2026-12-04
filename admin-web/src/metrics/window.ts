import { reactive } from 'vue'
import { api, currentEpoch, errorMessage, onEpochChange, StaleResponse } from '../api/client'
import type { ApiErrorBody, EventMetrics, Metrics } from '../api/types'
import { can } from '../session/session'
import { rangeFor, type WindowDays } from './range'

interface WindowState {
  days: WindowDays
  requestId: number
  loading: boolean
  board: Metrics | null
  events: EventMetrics | null
  boardError: string
  eventsError: string
  forbidden: string
}

export const metricsWindow = reactive<WindowState>({
  days: 7,
  requestId: 0,
  loading: false,
  board: null,
  events: null,
  boardError: '',
  eventsError: '',
  forbidden: '',
})

export function isCurrentRequest(ticketEpoch: number, ticketId: number, epoch: number, requestId: number): boolean {
  return ticketEpoch === epoch && ticketId === requestId
}

function resetWindow(): void {
  metricsWindow.requestId += 1
  metricsWindow.loading = false
  metricsWindow.board = null
  metricsWindow.events = null
  metricsWindow.boardError = ''
  metricsWindow.eventsError = ''
  metricsWindow.forbidden = ''
}

onEpochChange(resetWindow)

export async function loadWindow(days: WindowDays): Promise<void> {
  const requestId = ++metricsWindow.requestId
  const ticket = currentEpoch()
  metricsWindow.days = days
  metricsWindow.loading = true
  metricsWindow.board = null
  metricsWindow.events = null
  metricsWindow.boardError = ''
  metricsWindow.eventsError = ''
  metricsWindow.forbidden = ''
  const active = () => isCurrentRequest(ticket, requestId, currentEpoch(), metricsWindow.requestId)
  let committed = false

  if (!can('metrics.read')) {
    if (!active()) return
    metricsWindow.loading = false
    metricsWindow.forbidden = '缺少所需权限'
    return
  }

  try {
    const probe = await api<Metrics | ApiErrorBody>(ticket, 'GET', '/api/v1/admin/metrics')
    if (!active()) return
    if (probe.status === 403) {
      metricsWindow.forbidden = errorMessage(probe.body, '缺少所需权限')
      metricsWindow.loading = false
      return
    }
    if (probe.status !== 200 || !probe.body || !('asOf' in probe.body)) {
      metricsWindow.boardError = `看板读取失败（HTTP ${probe.status}），可重新选择时段重试。`
      metricsWindow.loading = false
      return
    }
    const range = rangeFor(probe.body.asOf, days)
    const query = `?from=${encodeURIComponent(range.from)}&to=${encodeURIComponent(range.to)}`
    let board = probe
    if (probe.body.from !== range.from || probe.body.to !== range.to) {
      board = await api<Metrics | ApiErrorBody>(ticket, 'GET', `/api/v1/admin/metrics${query}`)
      if (!active()) return
    }
    if (board.status === 403) {
      metricsWindow.forbidden = errorMessage(board.body, '缺少所需权限')
      metricsWindow.loading = false
      return
    }
    if (board.status !== 200 || !board.body || !('daily' in board.body)) {
      metricsWindow.boardError = `看板读取失败（HTTP ${board.status}），可重新选择时段重试。`
      metricsWindow.loading = false
      return
    }
    metricsWindow.board = board.body
    committed = true
    if (!can('events.read')) {
      metricsWindow.eventsError = '缺少所需权限'
      metricsWindow.loading = false
      return
    }
    const events = await api<EventMetrics | ApiErrorBody>(ticket, 'GET', `/api/v1/admin/metrics/events${query}`)
    if (!active()) return
    if (events.status === 200 && events.body && 'daily' in events.body) {
      if (events.body.from === board.body.from && events.body.to === board.body.to) metricsWindow.events = events.body
      else metricsWindow.eventsError = '统计区间不一致，请重试。'
    } else if (events.status === 403) {
      metricsWindow.eventsError = errorMessage(events.body, '缺少所需权限')
    } else {
      metricsWindow.eventsError = `活跃数据读取失败（HTTP ${events.status}），可重新选择时段重试。`
    }
    metricsWindow.loading = false
  } catch (error) {
    if (!active() || error instanceof StaleResponse) return
    if (committed) metricsWindow.eventsError = '连接失败，可重新选择时段重试。'
    else metricsWindow.boardError = '连接失败，可重新选择时段重试。'
    metricsWindow.loading = false
  }
}
