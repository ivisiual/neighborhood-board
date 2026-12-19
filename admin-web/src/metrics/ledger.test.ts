import { afterEach, describe, expect, it, vi } from 'vitest'
import { effectScope } from 'vue'
import { nextEpoch } from '../api/client'
import { state } from '../session/session'
import { ledgerCsv, ledgerTotals, orderFilters, useOrderLedger, yuan, type OrderLedger } from './ledger'
import { rangeFor, shiftDay } from './range'

const asOf = '2026-12-18T16:01:00Z'
const zero = { orders: 0, qty: 0, fen: 0 }
function fixture(days: 7 | 30 = 7): OrderLedger {
  const range = rangeFor(asOf, days)
  const daily = Array.from({ length: days }, (_, i) => ({
    day: shiftDay(range.from, i), submitted: { ...zero }, cancelled: { ...zero },
    pending: { ...zero }, completed: { ...zero },
  }))
  daily[0].submitted = { orders: 3, qty: 4, fen: 8249 }
  daily[0].completed = { orders: 1, qty: 1, fen: 1688 }
  daily[0].pending = { orders: 1, qty: 2, fen: 4762 }
  daily[0].cancelled = { orders: 1, qty: 1, fen: 1799 }
  daily[3].completed = daily[3].submitted = { orders: 1, qty: 1, fen: 1751 }
  return { ...range, timezone: 'Asia/Shanghai', asOf, daily }
}

describe('订单对账本', () => {
  it('按整数分合计全部状态且保留精确到分的金额', () => {
    const total = ledgerTotals(fixture())
    expect(total.submitted).toEqual({ orders: 4, qty: 5, fen: 10000 })
    expect(total.completed).toEqual({ orders: 2, qty: 2, fen: 3439 })
    expect(total.pending).toEqual({ orders: 1, qty: 2, fen: 4762 })
    expect(total.cancelled).toEqual({ orders: 1, qty: 1, fen: 1799 })
    expect(yuan(1)).toBe('0.01')
    expect(yuan(10000)).toBe('100.00')
    expect(yuan(Number.MAX_SAFE_INTEGER)).toBe('90071992547409.91')
  })

  it('缺日、日期乱序、分项不平或精度溢出不能展示和导出', () => {
    for (const mutate of [
      (r: OrderLedger) => r.daily.pop(),
      (r: OrderLedger) => r.daily.reverse(),
      (r: OrderLedger) => r.daily[0].pending.fen++,
      (r: OrderLedger) => r.daily[0].completed.orders++,
      (r: OrderLedger) => r.daily[0].submitted.qty++,
      (r: OrderLedger) => { r.daily[3].completed.fen = Number.MAX_SAFE_INTEGER },
      (r: OrderLedger) => { r.daily[3].completed.fen = -1 },
      (r: OrderLedger) => { r.daily[2].day = '=1+1' },
    ]) {
      const ledger = fixture()
      mutate(ledger)
      expect(() => ledgerCsv(ledger, '')).toThrow()
    }
  })

  it('CSV 只包含可信日期、固定来源标签及汇总字段，不复制原始敏感字段', () => {
    const ledger = fixture()
    Object.assign(ledger.daily[0], { memberId: 'private', title: '=1+1' })
    const rows = ledgerCsv(ledger, 'agent').trimEnd().split('\r\n')
    expect(rows).toHaveLength(9)
    expect(rows[0]).toContain('下单日期')
    expect(rows[1]).toContain('2026-12-13,智能下单,3,4,82.49')
    expect(rows[2]).toContain('2026-12-14,智能下单,0,0,0.00')
    expect(rows[8]).toContain('合计,智能下单,4,5,100.00')
    expect(rows.join('')).not.toMatch(/private|=1\+1/)
  })

  it('按下单日核查时包含所有状态，普通入口和异常参数保持待交接', () => {
    expect(orderFilters('2026-12-18', 'manual')).toEqual({ from:'2026-12-18', through:'2026-12-18', status:'', source:'manual' })
    expect(orderFilters('2026-12-18', undefined).status).toBe('')
    for (const [day, source] of [[undefined, undefined], ['2026-02-29','agent'], ['2026-12-18', ['agent']], ['=1+1','']]) {
      expect(orderFilters(day, source)).toEqual({ from:'', through:'', status:'SUBMITTED', source:'' })
    }
  })
})

describe('对账查询', () => {
  const scope = () => {
    state.me = {accountId:'A', communityId:'C', role:'ops', permissions:['orders.read']}
    const effect = effectScope()
    const ledger = effect.run(useOrderLedger)!
    return { ...ledger, stop: () => effect.stop() }
  }
  afterEach(() => { state.me = null; vi.unstubAllGlobals() })

  it('不需要看板权限，按服务器北京时间推算 30 天，查询时传来源和半开区间', async () => {
    const fetch = vi.fn().mockResolvedValueOnce(Response.json(fixture())).mockResolvedValueOnce(Response.json(fixture(30)))
    vi.stubGlobal('fetch', fetch)
    const ledger = scope()
    await ledger.load(30, 'manual')
    expect(fetch.mock.calls.map(call => call[0])).toEqual([
      '/api/v1/admin/metrics/order-ledger?source=manual',
      '/api/v1/admin/metrics/order-ledger?from=2026-11-20&to=2026-12-20&source=manual',
    ])
    expect(ledger.result.value?.report.daily).toHaveLength(30)
    ledger.stop()
  })

  it('观察员不发请求，撤权后清空上轮结果', async () => {
    const fetch = vi.fn().mockResolvedValueOnce(Response.json(fixture())).mockResolvedValueOnce(Response.json({}, {status:403}))
    vi.stubGlobal('fetch', fetch)
    const ledger = scope()
    await ledger.load(7, '')
    expect(ledger.result.value?.total.submitted.fen).toBe(10000)
    await ledger.load(7, '')
    expect(ledger.result.value).toBeNull()
    expect(ledger.error.value).toMatch(/权限/)
    state.me!.permissions = ['metrics.read']
    await ledger.load(7, '')
    expect(fetch).toHaveBeenCalledTimes(2)
    ledger.stop()
  })

  it('旧来源或上一个账号的慢请求不能覆盖当前结果', async () => {
    let finish!: (r: Response) => void
    const slow = () => new Promise<Response>(resolve => { finish = resolve })
    const fetch = vi.fn().mockImplementationOnce(slow).mockResolvedValueOnce(Response.json(fixture())).mockImplementationOnce(slow)
    vi.stubGlobal('fetch', fetch)
    const ledger = scope()
    const first = ledger.load(30, '')
    await ledger.load(7, 'agent')
    finish(Response.json(fixture()))
    await first
    expect(ledger.result.value?.source).toBe('agent')
    const last = ledger.load(30, 'manual')
    nextEpoch()
    finish(Response.json(fixture()))
    await last
    expect(ledger.result.value).toBeNull()
    expect(fetch).toHaveBeenCalledTimes(3)
    ledger.stop()
  })
})
