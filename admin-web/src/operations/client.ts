import { computed, onScopeDispose, ref, shallowRef } from 'vue'
import { api, currentEpoch, errorMessage, refreshCsrf, StaleResponse } from '../api/client'

export class HttpError extends Error {
  constructor(readonly status: number, readonly code: string, message: string) {
    super(message)
  }
}

function result<T>(status: number, body: T | null): T {
  if (status >= 200 && status < 300 && body !== null) return body
  const code = body && typeof body === 'object' && 'code' in body ? String(body.code) : ''
  throw new HttpError(status, code, errorMessage(body, '服务暂时无法返回结果。'))
}

export async function read<T>(path: string): Promise<T> {
  const { status, body } = await api<T>(currentEpoch(), 'GET', path)
  return result(status, body)
}

export async function write<T>(path: string, body: object, key: string, method: 'POST' | 'PATCH' = 'POST'): Promise<T> {
  const ticket = currentEpoch()
  const submit = () => api<T>(ticket, method, path, { body, idempotencyKey: key })
  let response = await submit()
  if (response.status === 403 && (response.body as { code?: string } | null)?.code === 'CSRF_INVALID') {
    await refreshCsrf(ticket)
    response = await submit()
  }
  return result(response.status, response.body)
}

interface CursorPage<T> {
  items: T[]
  nextCursor: string | null
}

export function useCursorList<T>(path: string) {
  const rows = shallowRef<T[]>([])
  const page = ref(1)
  const nextCursor = ref<string | null>(null)
  const loading = ref(false)
  const forbidden = ref(false)
  const error = ref('')
  // A collapsed filter bar must describe the submitted query, never the draft being edited.
  const applied = shallowRef<Record<string, string>>({})
  let cursors = ['']
  let sequence = 0
  onScopeDispose(() => { sequence++ })

  async function load() {
    const request = ++sequence
    loading.value = true
    forbidden.value = false
    error.value = ''
    rows.value = []
    nextCursor.value = null
    const params = new URLSearchParams({ limit: '20' })
    for (const [key, value] of Object.entries(applied.value)) {
      if (value.trim()) params.set(key, value.trim())
    }
    const cursor = cursors[page.value - 1]
    if (cursor) params.set('cursor', cursor)
    try {
      const data = await read<CursorPage<T>>(`${path}?${params}`)
      if (request !== sequence) return
      rows.value = data.items
      nextCursor.value = data.nextCursor
    } catch (cause) {
      if (request !== sequence || cause instanceof StaleResponse) return
      forbidden.value = cause instanceof HttpError && cause.status === 403
      error.value = cause instanceof HttpError ? cause.message : '列表读取失败，请重试。'
    } finally {
      if (request === sequence) loading.value = false
    }
  }

  function search(values: Record<string, string>) {
    applied.value = { ...values }
    cursors = ['']
    page.value = 1
    return load()
  }

  async function next() {
    if (loading.value || !nextCursor.value) return
    cursors[page.value] = nextCursor.value
    page.value++
    await load()
  }

  async function prev() {
    if (loading.value || page.value === 1) return
    page.value--
    await load()
  }

  return { rows, applied, page, hasNext: computed(() => Boolean(nextCursor.value)), loading, forbidden, error,
    search, reload: load, next, prev }
}
