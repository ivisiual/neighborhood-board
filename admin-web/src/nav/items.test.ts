import { describe, expect, it } from 'vitest'
import { visibleNav } from './items'

describe('navigation', () => {
  it('shows the summary pages for an observer', () => {
    expect(visibleNav(['metrics.read', 'events.read']).map(item => item.label)).toEqual(['运营看板', '每日明细'])
  })

  it('hides daily detail without events.read and the board without metrics.read', () => {
    expect(visibleNav(['metrics.read']).map(item => item.name)).toEqual(['board'])
    expect(visibleNav(['events.read']).map(item => item.name)).toEqual(['daily'])
    expect(visibleNav([])).toEqual([])
  })

  it('derives all operations and system links from granted read permissions', () => {
    const labels = visibleNav([
      'metrics.read', 'events.read', 'orders.read', 'members.read', 'posts.read',
      'comments.read', 'accounts.read', 'roles.read', 'audit.read', 'knowledge.read', 'flags.read', 'dictionaries.read',
    ]).map(item => item.label)
    expect(labels).toEqual(['运营看板', '每日明细', '订单履约', '住户审核', '帖子与留言', '客服知识', '账号与权限', '数据字典', '功能开关', '操作审计'])
    expect(visibleNav(['comments.read']).map(item => item.name)).toEqual(['content'])
    expect(visibleNav(['posts.read']).map(item => item.name)).toEqual(['content'])
  })
})
