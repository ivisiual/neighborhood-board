const SHANGHAI = 'Asia/Shanghai'

export type WindowDays = 7 | 30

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

export function shiftDay(day: string, days: number): string {
  const [year, month, date] = day.split('-').map(Number)
  if (!year || !month || !date) throw new Error('日期无效')
  const utc = new Date(Date.UTC(year, month - 1, date))
  utc.setUTCDate(utc.getUTCDate() + days)
  const nextMonth = String(utc.getUTCMonth() + 1).padStart(2, '0')
  const nextDate = String(utc.getUTCDate()).padStart(2, '0')
  return `${utc.getUTCFullYear()}-${nextMonth}-${nextDate}`
}

/**
 * Half-open Beijing window ending the day after the server's asOf.
 * The page shows `to` minus one day as the last included date.
 */
export function rangeFor(asOf: string, days: WindowDays): { from: string; to: string } {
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
