// All writes use the isolated fixture. Lose only the response after Java commits.
import assert from 'node:assert/strict'
import { randomBytes, randomUUID } from 'node:crypto'
import { withEnvironment } from './operations-fixture.mjs'
import { mini, openPage } from './wechat-page-fixture.mjs'

const java = mini('./java-client')
const config = mini('./config')
const password = randomBytes(12).toString('hex')
const tap = dataset => ({ currentTarget: { dataset } })

async function exercise({ javaUrl, sql }) {
  config.javaBase = javaUrl
  config.communityCode = 'D001'
  const writes = []
  let allow = false
  global.wx = {
    getDeviceInfo: () => ({ platform: 'devtools' }),
    getAccountInfoSync: () => ({ miniProgram: { envVersion: 'develop' } }),
    showModal({ success }) { success({ confirm: allow }) },
    async request({ method, url, header, data, success, fail }) {
      try {
        const { origin, pathname } = new URL(url)
        assert.equal(origin, javaUrl)
        const res = await fetch(url, { method, headers: header, body: JSON.stringify(data) })
        const body = res.status === 204 ? undefined : await res.json()
        if (res.ok && method === 'POST' && pathname.startsWith('/api/v1/orders/')) {
          writes.push({ path: pathname, key: header['Idempotency-Key'] })
          return fail({ errMsg: 'request:fail 测试丢弃操作成功回包' })
        }
        success({ statusCode: res.status, data: body, header: Object.fromEntries(res.headers) })
      } catch (err) { fail({ errMsg: err.message }) }
    }
  }

  const stock = () => Number(sql("SELECT remaining_qty FROM board.meal_offer WHERE id='00000000-0000-4000-8000-000000000301'"))
  async function reserve() {
    const draft = await java.createDraft({ offerId: '00000000-0000-4000-8000-000000000301', slot: 'dinner', qty: 2 }, randomUUID())
    const order = await java.confirmDraft(draft.draftId, randomUUID())
    assert.equal(order.totalFen, 3600)
    return order
  }
  async function finish(order, side, target) {
    const view = openPage('orders')
    await view.onShow()
    if (side === 'seller') await view.switchSide(tap({ side }))
    const click = tap({ id: order.orderId })
    await view.toggleDetail(click)
    const action = side === 'buyer' ? 'cancel' : 'complete'
    assert.equal(view.data.detail?.action, action, view.data.detailError || view.data.error)
    assert.equal(view.data.detail.totalFen, 3600)
    const count = writes.length
    allow = false
    await view.confirmAction(click)
    assert.equal(writes.length, count)
    allow = true
    await Promise.all([view.confirmAction(click), view.confirmAction(click)])
    assert.equal(writes.length, count + 1)
    assert.equal(writes[count].path, '/api/v1/orders/' + order.orderId + '/' + action)
    assert.ok(writes[count].key)
    assert.equal(view.data.detail?.status, target)
    assert.equal(view.data.detail.action, '')
    assert.equal(view.data.items.find(row => row.orderId === order.orderId).status, target)
    assert.equal(view.data.detail.steps.length, 2)
    assert.equal(view.data.detail.steps.at(-1).actor, side === 'buyer' ? '买家' : '供餐者')
    view.onUnload()
    assert.deepEqual(view.data.items, [])
  }
  try {
    await java.loginPhone('13900001001', password)
    assert.equal(stock(), 7)
    const first = await reserve()
    assert.equal(stock(), 5)
    const chat = openPage('chat')
    await chat.onShow()
    chat.setData({ turns: [{ id: 'receipt' }] })
    chat.attachOrder(0, first)
    chat.onHide()
    await finish(first, 'buyer', 'CANCELLED')
    await chat.onShow()
    assert.equal(chat.data.turns[0].order.status, 'CANCELLED')
    assert.equal(stock(), 7)
    const second = await reserve()
    await java.logout()
    await java.loginPhone('13900001002', password)
    await chat.onShow()
    assert.deepEqual(chat.data.turns, [])
    await finish(second, 'seller', 'COMPLETED')
    assert.equal(stock(), 5)
    assert.equal(sql('SELECT count(*) FROM board.order_action'), '4')
    await java.logout()
    await java.loginPhone('13900001001', password)
    assert.equal((await java.getOrder(second.orderId)).status, 'COMPLETED')
    console.log('两单均为 36 元，放弃操作不写入，重复点击与成功回包丢失后各写入一次，库存 7→5→7→5，四条流水，聊天和双方订单一致。')
  } finally {
    java.reset()
    delete global.wx
    delete global.Page
  }
}

await withEnvironment(exercise, {
  backendEnv: { APP_PHONE_DEMO_ENABLED: 'true', APP_PHONE_DEMO_PASSWORD: password },
})
