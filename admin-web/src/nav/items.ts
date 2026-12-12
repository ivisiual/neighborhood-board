export interface NavItem {
  name: 'board' | 'daily' | 'orders' | 'members' | 'content' | 'accounts' | 'dictionaries' | 'flags' | 'knowledge' | 'audit'
  label: string
  group: string
  permissions: string[]
  icon: 'dash' | 'stats' | 'order' | 'people' | 'message' | 'shield' | 'catalog' | 'sliders' | 'book' | 'log'
}

export const NAV_ITEMS: NavItem[] = [
  { name: 'board', label: '运营看板', group: '工作台', permissions: ['metrics.read'], icon: 'dash' },
  { name: 'daily', label: '每日明细', group: '工作台', permissions: ['events.read'], icon: 'stats' },
  { name: 'orders', label: '订单履约', group: '社区运营', permissions: ['orders.read'], icon: 'order' },
  { name: 'members', label: '住户审核', group: '社区运营', permissions: ['members.read'], icon: 'people' },
  { name: 'content', label: '帖子与留言', group: '社区运营', permissions: ['posts.read', 'comments.read'], icon: 'message' },
  { name: 'knowledge', label: '社区规则与客服知识', group: '社区运营', permissions: ['knowledge.read'], icon: 'book' },
  { name: 'accounts', label: '账号与权限', group: '系统管理', permissions: ['accounts.read', 'roles.read'], icon: 'shield' },
  { name: 'dictionaries', label: '数据字典', group: '系统管理', permissions: ['dictionaries.read'], icon: 'catalog' },
  { name: 'flags', label: '功能开关', group: '系统管理', permissions: ['flags.read'], icon: 'sliders' },
  { name: 'audit', label: '操作审计', group: '系统管理', permissions: ['audit.read'], icon: 'log' },
]

export function visibleNav(permissions: readonly string[]): NavItem[] {
  return NAV_ITEMS.filter(item => item.permissions.some(permission => permissions.includes(permission)))
}

export function dictionaryQuery(path: string, type: unknown): Record<string, string> {
  if (path === '/dictionaries' && (type === 'pickup' || type === 'reason')) return { type }
  return {}
}

export function localPage(path: unknown) {
  return NAV_ITEMS.some(item => path === '/' + item.name)
}
