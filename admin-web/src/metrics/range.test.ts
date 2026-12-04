import { describe, expect, it } from 'vitest'
import { periodLabel, rangeFor, shanghaiClock, shanghaiDay, shiftDay } from './range'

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
