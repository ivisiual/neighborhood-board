let epoch = 0
let csrf = ''
let clearProtected: () => void = () => {}
let onUnauthorized: (() => void) | null = null

export class StaleResponse extends Error {
  constructor() {
    super('stale')
    this.name = 'StaleResponse'
  }
}

export interface ApiResult<T> {
  status: number
  body: T | null
}

export function currentEpoch(): number {
  return epoch
}

/** Drop in-flight reads from the previous account. The CSRF header stays until the next refresh. */
export function nextEpoch(): number {
  epoch += 1
  clearProtected()
  return epoch
}

export function onEpochChange(clear: () => void): void {
  clearProtected = clear
}

export function setUnauthorizedHandler(handler: () => void): void {
  onUnauthorized = handler
}

export async function refreshCsrf(ticket: number): Promise<void> {
  const response = await fetch('/api/v1/admin/csrf', { credentials: 'same-origin', cache: 'no-store' })
  const text = await response.text()
  if (ticket !== epoch) throw new StaleResponse()
  if (!response.ok) throw new Error('无法获取 CSRF token')
  const body = text ? JSON.parse(text) as { token?: string } : null
  if (!body?.token) throw new Error('无法获取 CSRF token')
  if (ticket !== epoch) throw new StaleResponse()
  csrf = body.token
}

export async function api<T>(ticket: number, method: string, path: string, options?: {
  body?: unknown
  idempotencyKey?: string
  allow401?: boolean
}): Promise<ApiResult<T>> {
  const headers: Record<string, string> = {}
  if (method !== 'GET' && method !== 'HEAD') headers['X-CSRF-Token'] = csrf
  if (options?.idempotencyKey) headers['Idempotency-Key'] = options.idempotencyKey
  // Let fetch generate the multipart boundary, retaining CSRF and session checks.
  const upload = options?.body instanceof FormData ? options.body : null
  if (!upload && options?.body !== undefined) headers['Content-Type'] = 'application/json'
  const response = await fetch(path, {
    method,
    credentials: 'same-origin',
    cache: 'no-store',
    headers,
    body: upload ?? (options?.body === undefined ? undefined : JSON.stringify(options.body)),
  })
  const text = await response.text()
  if (ticket !== epoch) throw new StaleResponse()
  let body: T | null = null
  if (text) {
    try {
      body = JSON.parse(text) as T
    } catch {
      body = null
    }
  }
  if (response.status === 401 && !options?.allow401) {
    if (ticket === epoch) onUnauthorized?.()
    throw new StaleResponse()
  }
  return { status: response.status, body }
}

export function errorMessage(body: unknown, fallback: string): string {
  if (body && typeof body === 'object' && 'message' in body && typeof body.message === 'string' && body.message) {
    return body.message
  }
  return fallback
}
