const SHANGHAI = 'Asia/Shanghai'

export type WindowDays = 7 | 30
export interface DateRange { from: string; to: string }
export type RangeSelection = WindowDays | DateRange

function part(parts: Intl.DateTimeFormatPart[], type: Intl.DateTimeFormatPartTypes): string {
  const value = parts.find(item => item.type === type)?.value
  if (!value) throw new Error('无法解析北京时间')
  return value
}

/** Calendar day of an instant in Asia/Shanghai, independent of the browser timezone. */
export function shanghaiDay(iso: string): string {
  const parts = new Intl.DateTimeFormat('en-CA', {
    timeZone: SHANGHAI,
    year: 'numeric',
    month: '2-digit',
    day: '2-digit',
  }).formatToParts(new Date(iso))
  return `${part(parts, 'year')}-${part(parts, 'month')}-${part(parts, 'day')}`
}

export function isFutureShanghaiDay(day: string, now = new Date().toISOString()): boolean {
  if (!/^\d{4}-\d{2}-\d{2}$/.test(day)) return false
  const date = new Date(day + 'T00:00:00Z')
  return Number.isFinite(date.getTime()) && date.toISOString().slice(0, 10) === day && day > shanghaiDay(now)
}

export function shiftDay(day: string, days: number): string {
  const utc = new Date(day + 'T00:00:00Z')
  if (!Number.isFinite(utc.getTime())) throw new Error('日期无效。')
  utc.setUTCDate(utc.getUTCDate() + days)
  return utc.toISOString().split('T')[0]
}

/** The picker includes both endpoints, while Java accepts [from, to). */
export function customRange(from: string, through: string): DateRange {
  for (const day of [from, through]) {
    if (!/^\d{4}-\d{2}-\d{2}$/.test(day) || shiftDay(day, 0) !== day) throw new Error('请填写有效的开始和结束日期。')
  }
  if (through < from) throw new Error('结束日期应等于或晚于开始日期。')
  const span = (Date.parse(through) - Date.parse(from)) / 86_400_000 + 1
  if (span > 366) throw new Error('每次最多可查询 366 天。')
  return { from, to: shiftDay(through, 1) }
}

/**
 * Half-open Beijing window ending the day after the server's asOf.
 * The page shows `to` minus one day as the last included date.
 */
export function rangeFor(asOf: string, days: WindowDays): DateRange {
  const today = shanghaiDay(asOf)
  return { from: shiftDay(today, 1 - days), to: shiftDay(today, 1) }
}

export function shanghaiClock(iso: string): string {
  const parts = new Intl.DateTimeFormat('en-GB', {
    timeZone: SHANGHAI,
    hour: '2-digit',
    minute: '2-digit',
    hourCycle: 'h23',
  }).formatToParts(new Date(iso))
  return `${part(parts, 'hour')}:${part(parts, 'minute')}`
}

export function periodLabel(from: string, to: string, asOf: string): string {
  return `${from} 至 ${shiftDay(to, -1)} · 北京时间 ${shanghaiClock(asOf)} 更新`
}
