import { reactive } from 'vue'
import { api, currentEpoch, nextEpoch, refreshCsrf, setUnauthorizedHandler, StaleResponse } from '../api/client'
import type { AdminMe, ApiErrorBody } from '../api/types'

type Status = 'unknown' | 'anonymous' | 'authenticated'

export const state = reactive({
  status: 'unknown' as Status,
  me: null as AdminMe | null,
  notice: '',
})

let goLogin: (() => void) | null = null
let restoring: Promise<void> | null = null

export function bindRouter(replaceLogin: () => void): void {
  goLogin = replaceLogin
}

export function can(permission: string): boolean {
  return state.me?.permissions.includes(permission) ?? false
}

function redirectLogin(): void {
  goLogin?.()
}

function dropAccount(notice: string): void {
  nextEpoch()
  state.me = null
  state.status = 'anonymous'
  state.notice = notice
}

setUnauthorizedHandler(() => {
  if (state.status !== 'authenticated') return
  dropAccount('会话已失效，请重新登录。')
  redirectLogin()
})

export function restore(): Promise<void> {
  if (state.status !== 'unknown') return Promise.resolve()
  if (!restoring) {
    restoring = doRestore().finally(() => {
      restoring = null
    })
  }
  return restoring
}

async function doRestore(): Promise<void> {
  const ticket = currentEpoch()
  try {
    const result = await api<AdminMe | ApiErrorBody>(ticket, 'GET', '/api/v1/admin/session', { allow401: true })
    if (ticket !== currentEpoch()) return
    if (result.status === 200 && result.body && 'role' in result.body) {
      await refreshCsrf(ticket)
      if (ticket !== currentEpoch()) return
      state.me = result.body
      state.status = 'authenticated'
      return
    }
    state.me = null
    state.status = 'anonymous'
    if (result.status === 403 && result.body && 'message' in result.body) state.notice = result.body.message
  } catch (error) {
    if (error instanceof StaleResponse || ticket !== currentEpoch()) return
    state.me = null
    state.status = 'anonymous'
    state.notice = '无法连接管理服务，请稍后重试。'
  }
}

export type LoginFailure = 'unauthorized' | 'forbidden' | 'csrf' | 'rate' | 'failed' | 'offline' | 'stale'

export async function login(username: string, password: string): Promise<LoginFailure | null> {
  const ticket = nextEpoch()
  state.me = null
  state.status = 'anonymous'
  state.notice = ''
  try {
    const existing = await api<AdminMe>(ticket, 'GET', '/api/v1/admin/session', { allow401: true })
    if (ticket !== currentEpoch()) return 'stale'
    if (existing.status === 200) {
      await refreshCsrf(ticket)
      await api(ticket, 'DELETE', '/api/v1/admin/session', { allow401: true })
      if (ticket !== currentEpoch()) return 'stale'
    }
    await refreshCsrf(ticket)
    const result = await api<AdminMe | ApiErrorBody>(ticket, 'POST', '/api/v1/admin/session', {
      body: { username, password },
      allow401: true,
    })
    if (ticket !== currentEpoch()) return 'stale'
    if (result.status === 401) return 'unauthorized'
    if (result.status === 403) {
      return result.body && 'code' in result.body && result.body.code === 'CSRF_INVALID' ? 'csrf' : 'forbidden'
    }
    if (result.status === 429) return 'rate'
    if (result.status !== 200 || !result.body || !('role' in result.body)) return 'failed'
    await refreshCsrf(ticket)
    if (ticket !== currentEpoch()) return 'stale'
    state.me = result.body
    state.status = 'authenticated'
    return null
  } catch (error) {
    if (error instanceof StaleResponse || ticket !== currentEpoch()) return 'stale'
    return 'offline'
  }
}

let loggingOut = false

export async function logout(): Promise<void> {
  if (loggingOut) return
  if (state.status !== 'authenticated') {
    redirectLogin()
    return
  }
  loggingOut = true
  const ticket = currentEpoch()
  state.notice = ''
  try {
    let result = await api<ApiErrorBody>(ticket, 'DELETE', '/api/v1/admin/session', { allow401: true })
    if (ticket !== currentEpoch()) return
    if (result.status === 403 && result.body?.code === 'CSRF_INVALID') {
      await refreshCsrf(ticket)
      if (ticket !== currentEpoch()) return
      result = await api<ApiErrorBody>(ticket, 'DELETE', '/api/v1/admin/session', { allow401: true })
    }
    if (ticket !== currentEpoch()) return
    if (result.status === 204 || result.status === 401) {
      dropAccount('')
      redirectLogin()
      return
    }
    state.notice = '退出尚未确认，请再试一次。'
  } catch (error) {
    if (error instanceof StaleResponse || ticket !== currentEpoch()) return
    state.notice = '退出尚未确认，请再试一次。'
  } finally {
    loggingOut = false
  }
}
