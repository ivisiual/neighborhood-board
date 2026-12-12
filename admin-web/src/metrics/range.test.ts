import { describe, expect, it } from 'vitest'
import { customRange, isFutureShanghaiDay, periodLabel, rangeFor, shanghaiClock, shanghaiDay, shiftDay } from './range'

describe('Beijing windows', () => {
  it('uses the Shanghai calendar date of asOf, including across UTC midnight', () => {
    expect(shanghaiDay('2026-12-02T16:00:00Z')).toBe('2026-12-03')
    expect(shanghaiDay('2026-12-02T15:59:59Z')).toBe('2026-12-02')
  })

  it('builds a half-open 7 and 30 day window ending the day after asOf', () => {
    const asOf = '2026-12-03T22:53:39+08:00'
    expect(rangeFor(asOf, 7)).toEqual({ from: '2026-11-27', to: '2026-12-04' })
    expect(rangeFor(asOf, 30)).toEqual({ from: '2026-11-04', to: '2026-12-04' })
    expect(shiftDay('2026-12-04', -1)).toBe('2026-12-03')
  })

  it('includes the last day, handles leap years, and accepts a single day or 366 dates', () => {
    expect(customRange('2026-12-31', '2026-12-31')).toEqual({ from: '2026-12-31', to: '2027-01-01' })
    expect(customRange('2024-01-01', '2024-12-31')).toEqual({ from: '2024-01-01', to: '2025-01-01' })
    expect(customRange('2024-02-29', '2024-02-29').to).toBe('2024-03-01')
  })

  it('rejects empty, reversed, non-calendar and overlong dates', () => {
    expect(() => customRange('', '2026-12-04')).toThrow()
    expect(() => customRange('2026-12-05', '2026-12-04')).toThrow()
    expect(() => customRange('2025-02-29', '2025-03-01')).toThrow()
    expect(() => customRange('2024-01-01', '2025-01-01')).toThrow('366')
  })

  it('crosses the year boundary', () => {
    expect(rangeFor('2026-01-01T00:30:00+08:00', 7)).toEqual({ from: '2025-12-26', to: '2026-01-02' })
  })

  it('labels the last included day and the Shanghai clock', () => {
    expect(shanghaiClock('2026-12-03T00:05:00+08:00')).toBe('00:05')
    expect(periodLabel('2026-11-27', '2026-12-04', '2026-12-03T22:53:39+08:00')).toBe(
      '2026-11-27 至 2026-12-03 · 北京时间 22:53 更新',
    )
  })
})

describe('early order handover warning', () => {
  it('warns immediately before Shanghai midnight, but not on or after the service day', () => {
    expect(isFutureShanghaiDay('2027-01-01', '2026-12-31T15:59:59.999Z')).toBe(true)
    expect(isFutureShanghaiDay('2027-01-01', '2026-12-31T16:00:00.000Z')).toBe(false)
    expect(isFutureShanghaiDay('2027-01-01', '2027-01-02T00:00:00+08:00')).toBe(false)
  })

  it('only warns for an unambiguous calendar date', () => {
    const now = '2026-12-05T03:35:00+08:00'
    expect(isFutureShanghaiDay('2026-12-06', now)).toBe(true)
    for (const value of ['', '2026-12-6', '2027-02-29', '2027-13-01', '未知']) {
      expect(isFutureShanghaiDay(value, now)).toBe(false)
    }
  })
})
