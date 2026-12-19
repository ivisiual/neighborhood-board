import { describe, expect, it } from 'vitest'
import { dictionaryQuery, localPage, pageQuery, visibleNav } from './items'

describe('navigation', () => {
  it('shows the summary pages for an observer', () => {
    expect(visibleNav(['metrics.read', 'events.read']).map(item => item.label)).toEqual(['运营看板', '每日明细'])
  })

  it('hides daily detail without events.read and the board without metrics.read', () => {
    expect(visibleNav(['metrics.read']).map(item => item.name)).toEqual(['board'])
    expect(visibleNav(['events.read']).map(item => item.name)).toEqual(['daily'])
    expect(visibleNav([])).toEqual([])
  })

  it('requires orders.read for both reconciliation and fulfillment', () => {
    expect(visibleNav(['orders.read']).map(item => item.name)).toEqual(['orders', 'ledger'])
    expect(visibleNav(['orders.complete'])).toEqual([])
    expect(localPage('/ledger')).toBe(true)
  })

  it('round-trips only whitelisted ledger filters through login and keeps dictionary filters separate', () => {
    const filters = { from: '2026-12-01', through: '2026-12-18', source: 'agent' }
    const login = { redirect: '/ledger', ...pageQuery('/ledger', { ...filters, type:'pickup', private:'secret' }) }
    expect(pageQuery(login.redirect, login)).toEqual(filters)
    expect(pageQuery('/ledger', { days:'30', source:'manual', type:'pickup' })).toEqual({ days:'30', source:'manual' })
    expect(pageQuery('/ledger', { ...filters, through:'2026-12-32', source:['agent'] })).toEqual({})
    expect(pageQuery('/dictionaries', { ...filters, type:'reason' })).toEqual({ type:'reason' })
  })

  it('keeps rule and dictionary navigation independent of write privileges', () => {
    expect(visibleNav(['knowledge.read']).map(item => item.label)).toEqual(['社区规则与客服知识'])
    expect(visibleNav(['dictionaries.read']).map(item => item.label)).toEqual(['数据字典'])
    expect(visibleNav(['knowledge.write', 'dictionaries.write'])).toEqual([])
  })

  it('restores only local configuration pages and known dictionary types', () => {
    expect(localPage('/knowledge')).toBe(true)
    expect(localPage('/dictionaries')).toBe(true)
    expect(localPage('//external/knowledge')).toBe(false)
    expect(dictionaryQuery('/knowledge', 'reason')).toEqual({})
    expect(dictionaryQuery('/dictionaries', ['reason', 'pickup'])).toEqual({})
    expect(dictionaryQuery('/dictionaries', 'extra')).toEqual({})
    for (const type of ['reason', 'pickup']) expect(dictionaryQuery('/dictionaries', type)).toEqual({ type })
  })

  it('derives all operations and system links from granted read permissions', () => {
    const labels = visibleNav([
      'metrics.read', 'events.read', 'orders.read', 'members.read', 'posts.read',
      'comments.read', 'accounts.read', 'roles.read', 'audit.read', 'knowledge.read', 'flags.read', 'dictionaries.read',
    ]).map(item => item.label)
    expect(labels).toEqual(['运营看板', '每日明细', '订单履约', '订单对账本', '住户审核', '帖子与留言', '社区规则与客服知识', '账号与权限', '数据字典', '功能开关', '操作审计'])
    expect(visibleNav(['comments.read']).map(item => item.name)).toEqual(['content'])
    expect(visibleNav(['posts.read']).map(item => item.name)).toEqual(['content'])
  })
})
