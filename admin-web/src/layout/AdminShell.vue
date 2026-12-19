<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { RouterLink, RouterView, useRoute } from 'vue-router'
import Icon from '../components/Icon.vue'
import { roleLabel } from '../metrics/format'
import { visibleNav } from '../nav/items'
import { can, logout, state } from '../session/session'

const route = useRoute()
const menuOpen = ref(false)
const toggle = ref<HTMLButtonElement>()
const navigation = ref<HTMLElement>()
const items = computed(() => visibleNav(state.me?.permissions ?? []))
const shortcuts = computed(() => {
  const labels = new Map([['board', '看板'], ['orders', '订单'], ['ledger', '对账'], ['members', '审核']])
  if (!can('orders.read')) labels.set('daily', '明细')
  return items.value.filter(item => labels.has(item.name)).map(item => ({ ...item, label: labels.get(item.name) }))
})
const moreActive = computed(() => menuOpen.value || !shortcuts.value.some(item => item.name === route.name))
const compact = window.matchMedia('(max-width: 760px), (max-width: 960px) and (max-height: 500px)')
function closeMenu() { menuOpen.value = false }
function dismissMenu() {
  if (!menuOpen.value) return
  closeMenu()
  toggle.value?.focus({ preventScroll: true })
}
async function toggleMenu() {
  if (menuOpen.value) return dismissMenu()
  menuOpen.value = true
  await nextTick()
  navigation.value?.querySelector('a')?.focus({ preventScroll: true })
}
onMounted(() => compact.addEventListener('change', closeMenu))
onBeforeUnmount(() => compact.removeEventListener('change', closeMenu))
const groups = computed(() => [...new Set(items.value.map(item => item.group))])
const allowed = computed(() => items.value.some(item => item.name === route.name))
const title = computed(() => route.meta.title || '运营看板')
const role = computed(() => roleLabel(state.me?.role))

watch(() => route.name, () => {
  menuOpen.value = false
  document.title = `${title.value} · 邻里集运营管理台`
}, { immediate: true })

async function onLogout() {
  menuOpen.value = false
  await logout()
}
</script>

<template>
  <div class="ops-layout" :class="{ 'menu-open': menuOpen }" @keydown.esc="dismissMenu">
    <div v-if="menuOpen" class="nav-backdrop" aria-hidden="true" @click="dismissMenu"></div>
    <aside id="ops-sidebar" class="ops-sidebar">
      <div class="ops-brand">
        <span class="ops-mark" aria-hidden="true">邻</span>
        <div>
          <strong>邻里集</strong>
          <small>社区运营管理台</small>
        </div>
      </div>
      <nav id="ops-nav" ref="navigation" aria-label="主导航">
        <div v-for="group in groups" :key="group" class="nav-set">
          <h2>{{ group }}</h2>
          <RouterLink v-for="item in items.filter(item => item.group === group)" :key="item.name" :to="{ name: item.name }" @click="menuOpen = false">
            <Icon :name="item.icon" />
            {{ item.label }}
          </RouterLink>
        </div>
      </nav>
      <section v-if="!can('dictionaries.read') || !can('knowledge.read')" class="role-help" aria-label="其他账号权限">
        <h2>需要切换账号</h2>
        <RouterLink v-if="!can('dictionaries.read')" :to="{ name: 'dictionaries' }" @click="menuOpen = false">
          数据字典 <small>需超级管理员</small>
        </RouterLink>
        <RouterLink v-if="!can('knowledge.read')" :to="{ name: 'knowledge' }" @click="menuOpen = false">
          社区规则 <small>需运营员或超级管理员</small>
        </RouterLink>
      </section>
      <div class="ops-side-foot">本地开发环境</div>
    </aside>
    <div class="ops-workarea">
      <header class="ops-top">
        <div class="ops-crumbs">
          <nav class="quick-nav" aria-label="快捷导航">
            <RouterLink v-for="item in shortcuts" :key="item.name" :to="{ name: item.name }" @click="closeMenu">
              <Icon :name="item.icon" />{{ item.label }}
            </RouterLink>
            <button
              id="menu-toggle" ref="toggle"
              type="button"
              :class="{ selected: moreActive }"
              :aria-expanded="menuOpen"
              :aria-label="menuOpen ? '收起导航' : '展开导航'"
              aria-controls="ops-sidebar"
              @click="toggleMenu"
            >
              <Icon name="menu" /><span>{{ menuOpen ? '收起' : '更多' }}</span>
            </button>
          </nav>
          <span class="mobile-mark" aria-hidden="true">邻</span>
          <strong>运营管理台</strong>
          <span class="crumb-slash" aria-hidden="true">/</span>
          <span id="current-crumb">{{ title }}</span>
        </div>
        <div class="ops-account">
          <span class="role-tag">
            <span class="role-dot" aria-hidden="true"><Icon name="shield" /></span>
            <span id="role-label" role="status" :data-role="state.me?.role">{{ role }}</span>
          </span>
          <button id="logout" type="button" @click="onLogout">退出</button>
        </div>
      </header>
      <p v-if="state.notice && state.status === 'authenticated'" id="session-notice" class="session-notice" role="alert">
        {{ state.notice }}
      </p>
      <main class="ops-main" :inert="menuOpen">
        <RouterView v-if="allowed" :key="state.me?.accountId" />
        <section v-else-if="route.name === 'dictionaries' || route.name === 'knowledge'" class="dash-state" role="alert">
          <p>当前账号缺少所需权限。</p>
          <p v-if="route.name === 'dictionaries'">请使用超级管理员账号维护公共取餐点和内容处置原因。</p>
          <p v-else>请使用运营员或超级管理员账号维护社区规则与客服知识。</p>
          <button type="button" class="op-btn" @click="onLogout">退出并切换账号</button>
        </section>
        <section v-else class="dash-state" role="alert">缺少所需权限，无法查看{{ title }}。</section>
      </main>
    </div>
  </div>
</template>

<style scoped>
.role-help { border-top: 1px solid #37594b; margin-bottom: 18px; padding: 14px 12px 0 }
.role-help h2 { color: #a6bba9; font-size: 12px; margin: 0 0 8px }
.role-help a { display: grid; gap: 2px; padding-block: 6px; font-size: 14px }
.role-help a:hover { text-decoration: underline }
.role-help small { color: #c2d2bf }
</style>
