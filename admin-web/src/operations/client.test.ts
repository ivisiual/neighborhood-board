import { effectScope } from 'vue'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { useCursorList, write } from './client'

const json = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status })
afterEach(() => vi.unstubAllGlobals())

describe('operations requests', () => {
  it('discards a late page from a previous filter and uses the cursor belonging to the current filter', async () => {
    let resolveOld!: (reply: Response) => void
    const slow = new Promise<Response>(resolve => { resolveOld = resolve })
    const fetcher = vi.fn<typeof fetch>()
      .mockReturnValueOnce(slow)
      .mockResolvedValueOnce(json({ items: ['new'], nextCursor: 'current+/=' }))
      .mockResolvedValueOnce(json({ items: ['second'], nextCursor: null }))
    vi.stubGlobal('fetch', fetcher)
    const scope = effectScope()
    try {
      const list = scope.run(() => useCursorList<string>('/api/v1/admin/members'))!
      const old = list.search({ q: '原筛选' })
      await list.search({ q: '新筛选' })
      resolveOld(json({ items: ['old'], nextCursor: 'stale' }))
      await old
      expect(list.rows.value).toEqual(['new'])
      expect(list.applied.value).toEqual({ q: '新筛选' })
      await list.next()
      const url = new URL(String(fetcher.mock.calls[2][0]), 'http://localhost')
      expect(url.searchParams.get('cursor')).toBe('current+/=')
      expect(url.searchParams.get('q')).toBe('新筛选')
      expect(list.page.value).toBe(2)
      expect(list.hasNext.value).toBe(false)
      expect(list.rows.value).toEqual(['second'])
      expect(list.applied.value).toEqual({ q: '新筛选' })
    } finally {
      scope.stop()
    }
  })

  it.each(['POST', 'PATCH'] as const)('renews a rejected CSRF token and reuses the original %s confirmation', async method => {
    const fetcher = vi.fn<typeof fetch>()
      .mockResolvedValueOnce(json({ code: 'CSRF_INVALID' }, 403))
      .mockResolvedValueOnce(json({ token: 'fixture-csrf' }))
      .mockResolvedValueOnce(json({ status: 'COMPLETED' }))
    vi.stubGlobal('fetch', fetcher)
    const path = '/api/v1/admin/orders/fixture/complete'
    await expect(write(path, { version: 2 }, 'fixture-key', method)).resolves.toEqual({ status: 'COMPLETED' })
    const [first, csrf, retry] = fetcher.mock.calls
    expect(csrf[0]).toBe('/api/v1/admin/csrf')
    expect(first[1]?.method).toBe(method)
    expect(retry[1]?.method).toBe(method)
    expect(retry[0]).toBe(path)
    expect(retry[1]?.body).toBe(first[1]?.body)
    expect(new Headers(first[1]?.headers).get('Idempotency-Key')).toBe('fixture-key')
    const headers = new Headers(retry[1]?.headers)
    expect(headers.get('Idempotency-Key')).toBe('fixture-key')
    expect(headers.get('X-CSRF-Token')).toBe('fixture-csrf')
  })
})
