import type { AdminRole } from '../api/types'

const numberFormat = new Intl.NumberFormat('zh-CN')

export function formatCount(value: number): string {
  return numberFormat.format(value)
}

/** Null means the denominator was zero. Zero is a real rate. */
export function formatRate(value: number | null | undefined): string {
  if (value == null || Number.isNaN(value)) return '无数据'
  const scaled = Math.round(value * 1000) / 10
  const text = Number.isInteger(scaled) ? String(scaled) : scaled.toFixed(1)
  return `${text}%`
}

export function aggregateRate(numerator: number, denominator: number): number | null {
  if (denominator === 0) return null
  return numerator / denominator
}

export function sourceLabel(source: string): string {
  if (source === 'manual') return '手动下单'
  if (source === 'agent') return '智能下单'
  return source
}

const ROLE_LABELS: Record<AdminRole, string> = {
  viewer: '观察员',
  ops: '运营员',
  super: '超级管理员',
}

export function roleLabel(role: AdminRole | undefined): string {
  if (!role) return ''
  return ROLE_LABELS[role]
}

export const EVENT_LABELS: Record<string, string> = {
  board_view: '大厅浏览',
  post_view: '帖子浏览',
  post_published: '首次发帖',
  comment_created: '首次留言',
  faq_answered: '规则答复有依据',
  faq_unanswered: '规则答复缺依据',
  order_draft_created: '草稿创建',
  order_submitted: '订单提交',
  order_completed: '订单完成',
  order_cancelled: '订单取消',
  agent_open: '打开客服',
}

export function eventLabel(name: string): string {
  return EVENT_LABELS[name] ?? '业务事件'
}
