import { describe, expect, it } from 'vitest'
import { aggregateRate, formatCount, formatRate } from './format'

describe('rates', () => {
  it('shows 0% when the rate is zero and 无数据 when the denominator is missing', () => {
    expect(formatRate(0)).toBe('0%')
    expect(formatRate(0.0)).toBe('0%')
    expect(formatRate(null)).toBe('无数据')
    expect(formatRate(undefined)).toBe('无数据')
    expect(formatRate(0)).not.toBe(formatRate(null))
  })

  it('formats partial rates from the metrics contract', () => {
    expect(formatRate(0.5)).toBe('50%')
    expect(formatRate(0.792)).toBe('79.2%')
    expect(formatRate(1)).toBe('100%')
    expect(formatCount(0)).toBe('0')
  })

  it('aggregates citation only when there were rule answers', () => {
    expect(aggregateRate(0, 0)).toBeNull()
    expect(aggregateRate(0, 1)).toBe(0)
    expect(formatRate(aggregateRate(0, 0))).toBe('无数据')
    expect(formatRate(aggregateRate(0, 1))).toBe('0%')
    expect(formatRate(aggregateRate(1, 2))).toBe('50%')
  })
})
