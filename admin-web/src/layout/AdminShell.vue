<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { RouterLink, RouterView, useRoute } from 'vue-router'
import Icon from '../components/Icon.vue'
import { roleLabel } from '../metrics/format'
import { visibleNav } from '../nav/items'
import { logout, state } from '../session/session'

const route = useRoute()
const menuOpen = ref(false)
const items = computed(() => visibleNav(state.me?.permissions ?? []))
const groups = computed(() => [...new Set(items.value.map(item => item.group))])
const allowed = computed(() => items.value.some(item => item.name === route.name))
const title = computed(() => route.meta.title || '运营看板')
const role = computed(() => roleLabel(state.me?.role))

watch(() => route.name, () => {
  menuOpen.value = false
  document.title = `${title.value} · 邻里集运营管理台`
})

async function onLogout() {
  menuOpen.value = false
  await logout()
}
</script>

<template>
  <div class="ops-layout" :class="{ 'menu-open': menuOpen }">
    <aside id="ops-sidebar" class="ops-sidebar">
      <div class="ops-brand">
        <span class="ops-mark" aria-hidden="true">邻</span>
        <div>
          <strong>邻里集</strong>
          <small>社区运营管理台</small>
        </div>
      </div>
      <nav id="ops-nav" aria-label="主导航">
        <div v-for="group in groups" :key="group" class="nav-set">
          <h2>{{ group }}</h2>
          <RouterLink v-for="item in items.filter(item => item.group === group)" :key="item.name" :to="{ name: item.name }">
            <Icon :name="item.icon" />
            {{ item.label }}
          </RouterLink>
        </div>
      </nav>
      <div class="ops-side-foot">本地开发环境</div>
    </aside>
    <div class="ops-workarea">
      <header class="ops-top">
        <div class="ops-crumbs">
          <button
            id="menu-toggle"
            type="button"
            :aria-expanded="menuOpen ? 'true' : 'false'"
            :aria-label="menuOpen ? '收起导航' : '展开导航'"
            aria-controls="ops-sidebar"
            @click="menuOpen = !menuOpen"
          >
            <Icon name="menu" />
          </button>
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
      <main class="ops-main">
        <RouterView v-if="allowed" :key="state.me?.accountId" />
        <section v-else class="dash-state" role="alert">缺少所需权限，无法查看{{ title }}。</section>
      </main>
    </div>
  </div>
</template>
