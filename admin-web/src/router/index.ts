import { createRouter, createWebHistory } from 'vue-router'
import { localPage, pageQuery } from '../nav/items'
import AdminShell from '../layout/AdminShell.vue'
import { restore, state } from '../session/session'
import DailyView from '../views/DailyView.vue'
import DashboardView from '../views/DashboardView.vue'
import LoginView from '../views/LoginView.vue'

export const router = createRouter({
  history: createWebHistory('/admin/'),
  scrollBehavior(to, from, saved) {
    return saved ?? (to.name !== from.name ? { top: 0 } : false)
  },
  routes: [
    { path: '/login', name: 'login', component: LoginView, meta: { public: true, title: '登录' } },
    {
      path: '/',
      component: AdminShell,
      children: [
        { path: '', redirect: { name: 'board' } },
        { path: 'board', name: 'board', component: DashboardView, meta: { permission: 'metrics.read', title: '运营看板' } },
        { path: 'orders', name: 'orders', component: () => import('../views/OrdersView.vue'), meta: { title: '订单履约' } },
        { path: 'ledger', name: 'ledger', component: () => import('../views/LedgerView.vue'), meta: { permission: 'orders.read', title: '订单对账本' } },
        { path: 'members', name: 'members', component: () => import('../views/MembersView.vue'), meta: { title: '住户审核' } },
        { path: 'content', name: 'content', component: () => import('../views/ContentView.vue'), meta: { title: '帖子与留言' } },
        { path: 'rules', redirect: { name: 'knowledge' } },
        { path: 'knowledge', name: 'knowledge', component: () => import('../views/KnowledgeView.vue'), meta: { title: '社区规则与客服知识' } },
        { path: 'accounts', name: 'accounts', component: () => import('../views/AccountsView.vue'), meta: { title: '账号与权限' } },
        { path: 'dictionaries', name: 'dictionaries', component: () => import('../views/DictionariesView.vue'), meta: { title: '数据字典' } },
        { path: 'flags', name: 'flags', component: () => import('../views/FlagsView.vue'), meta: { title: '功能开关' } },
        { path: 'audit', name: 'audit', component: () => import('../views/AuditView.vue'), meta: { title: '操作审计' } },
        { path: 'daily', name: 'daily', component: DailyView, meta: { permission: 'events.read', title: '每日明细' } },
      ],
    },
    { path: '/:pathMatch(.*)*', redirect: { name: 'board' } },
  ],
})

router.beforeEach(async (to) => {
  await restore()
  if (to.name === 'login') {
    if (state.status === 'authenticated') return { name: 'board' }
    return true
  }
  if (state.status !== 'authenticated') {
    const redirect = localPage(to.path) ? to.path : undefined
    return { name: 'login', query: redirect ? { redirect, ...pageQuery(to.path, to.query) } : {} }
  }
  return true
})
