<script setup lang="ts">
import { ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { localPage } from '../nav/items'
import { login, state, type LoginFailure } from '../session/session'

const route = useRoute()
const router = useRouter()
const username = ref('demo-viewer')
const password = ref('')
const pending = ref(false)
const message = ref('')

const picks = [
  { username: 'demo-viewer', label: '观察员' },
  { username: 'demo-ops', label: '运营员' },
  { username: 'demo-super', label: '超级管理员' },
]

const failureText: Record<Exclude<LoginFailure, 'stale'>, string> = {
  unauthorized: '账号或密码错误。',
  forbidden: '缺少所需权限。',
  csrf: '请重新获取 CSRF token。',
  rate: '尝试过于频繁，请稍后重试。',
  failed: '登录失败，请稍后重试。',
  offline: '无法连接管理服务，请稍后重试。',
}

function safeRedirect(): string {
  const redirect = route.query.redirect
  if (typeof redirect === 'string' && localPage(redirect)) return redirect
  return '/board'
}

async function submit() {
  if (pending.value) return
  pending.value = true
  message.value = ''
  const typed = password.value
  password.value = ''
  try {
    const failure = await login(username.value, typed)
    if (failure === null && state.status === 'authenticated') {
      await router.replace(safeRedirect())
      return
    }
    if (failure && failure !== 'stale') message.value = failureText[failure]
  } finally {
    pending.value = false
  }
}
</script>

<template>
  <div class="auth-view">
    <div class="auth-card">
      <div class="auth-brand">
        <div class="ops-brand">
          <span class="ops-mark" aria-hidden="true">邻</span>
          <div>
            <strong>邻里集</strong>
            <small>社区运营管理台</small>
          </div>
        </div>
      </div>
      <form class="auth-form" @submit.prevent="submit">
        <h1>登录管理台</h1>
        <label for="username">开发账号
          <input id="username" v-model="username" autocomplete="username" required>
        </label>
        <div class="auth-picks" role="group" aria-label="选择开发账号">
          <button
            v-for="pick in picks"
            :key="pick.username"
            type="button"
            :data-account="pick.username"
            :aria-pressed="username === pick.username"
            @click="username = pick.username"
          >
            {{ pick.label }}
          </button>
        </div>
        <label for="password">密码
          <input id="password" v-model="password" type="password" autocomplete="current-password" required>
        </label>
        <p id="auth-message" role="status" aria-live="polite">{{ message || state.notice }}</p>
        <button id="login" type="submit" :disabled="pending">登录</button>
      </form>
    </div>
  </div>
</template>
