import { describe, expect, it } from 'vitest'
import { isCurrentRequest } from './window'

describe('in-flight reads', () => {
  it('keeps only the latest request from the current account', () => {
    expect(isCurrentRequest(2, 4, 2, 4)).toBe(true)
    expect(isCurrentRequest(2, 3, 2, 4)).toBe(false)
    expect(isCurrentRequest(1, 4, 2, 4)).toBe(false)
  })
})
