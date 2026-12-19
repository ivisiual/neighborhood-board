import assert from 'node:assert/strict'
import { randomUUID } from 'node:crypto'
import { mkdir, writeFile } from 'node:fs/promises'
import { join } from 'node:path'
import puppeteer from 'puppeteer-core'
import { button, login, textAppears } from './browser-helpers.mjs'
import { withEnvironment } from './operations-fixture.mjs'
import { createItem } from './verify-config.mjs'
import { mini, openPage } from './wechat-page-fixture.mjs'

const java = mini('./java-client')
const config = mini('./config')
const clock = new Date()
const day = new Date(clock.getTime() + 32 * 3600000).toISOString().slice(0, 10) // tomorrow in Shanghai
const unitPriceFen = 1685
const initialStock = 7
const qty = 2
const event = (dataset, value) => ({ currentTarget: { dataset }, detail: { value } })

// Only the developer-login persona selection and the deliberate lost response belong to the host.
// Every business request, including the first confirmation, goes to the selected Java service.
function nativeHost(javaUrl) {
  let persona = 'seller'
  const host = { route: '', dropNextConfirm: false, confirmations: [], offerInput: null,
    switchBuyer() { java.reset(); persona = 'approved'; this.route = '' } }
  config.javaBase = javaUrl
  config.communityCode = 'D001'
  config.localTestResident = true
  global.wx = {
    getDeviceInfo: () => ({ platform: 'devtools' }),
    getAccountInfoSync: () => ({ miniProgram: { envVersion: 'develop' } }),
    navigateTo({ url }) { host.route = url },
    redirectTo({ url }) { host.route = url },
    async request({ method, url, header, data, success, fail }) {
      try {
        const { origin, pathname } = new URL(url)
        assert.equal(origin, javaUrl)
        if (pathname === '/api/v1/dev/sessions') data = { persona }
        if (pathname === '/api/v1/posts' && method === 'POST') host.offerInput = data.offer
        const response = await fetch(url, { method, headers: header, body: data === undefined ? undefined : JSON.stringify(data) })
        const raw = await response.text()
        const reply = raw ? JSON.parse(raw) : undefined
        if (response.ok && method === 'POST' && pathname.endsWith('/confirm')) {
          host.confirmations.push({ key: header['Idempotency-Key'], orderId: reply.orderId })
          if (host.dropNextConfirm) {
            host.dropNextConfirm = false
            return fail({ errMsg: 'request:fail 联调模拟确认回包丢失' })
          }
        }
        success({ statusCode: response.status, header: Object.fromEntries(response.headers), data: reply })
      } catch (err) { fail({ errMsg: err.message }) }
    }
  }
  return host
}

async function adminGet(page, path) {
  const result = await page.evaluate(async path => {
    const r = await fetch(path)
    return { status: r.status, body: await r.json() }
  }, path)
  assert.equal(result.status, 200, path)
  return result.body
}

async function pickupForTest(admin, webUrl, marker) {
  await admin.goto(webUrl + '/admin/dictionaries?type=pickup')
  if (marker) {
    const initialPosts = await adminGet(admin, '/api/v1/admin/posts?q=' + encodeURIComponent(marker))
    assert.deepEqual(initialPosts.items.map(row => row.title), [marker], 'Vue 必须代理至本轮的隔离库')
    return createItem(admin, 'pickup', 'E2E_PICKUP', '联调公区取餐台')
  }
  const { items } = await adminGet(admin, '/api/v1/admin/dictionaries/pickup/items?enabled=true')
  assert.ok(items.length, 'D001 后台需要至少一个已启用的取餐点')
  return items[0]
}

async function publish(host, point, title) {
  const form = openPage('compose')
  await form.onShow()
  assert.ok(form.data.ready && !form.data.publishUnavailable, form.data.error || '住户发布入口不可用')
  form.choose(event({ i: 1 }))
  await form.toggleBooking(event({}, true))
  const index = form.data.pickup.findIndex(item => item.code === point.code && item.label === point.label)
  assert.ok(index >= 0, form.data.pickupError || '后台启用的取餐点必须出现在发布表单')
  form.selectPickup(event({}, String(index + 1))) // the first picker item is the unselected placeholder
  assert.equal(form.data.pickupCode, point.code)
  form.chooseMeal(event({ value: 'dinner' }))
  const fields = { title, body: '电脑双住户验收，已在后台数据字典选择取餐点。', price: '16.85', stock: String(initialStock),
    day, endDay: day, time: '16:45' }
  for (const [field, value] of Object.entries(fields)) form.edit(event({ field }, value))
  await form.submit()
  assert.equal(form.data.error, '')
  assert.equal(host.offerInput?.pickupCode, point.code)
  assert.equal(host.offerInput.unitPriceFen, unitPriceFen)
  assert.equal(host.offerInput.remainingQty, initialStock)
  assert.match(host.route, /^\/pages\/detail\/index\?id=[0-9a-f-]{36}$/)
  form.onUnload()
  const postId = new URL(host.route, 'http://localhost').searchParams.get('id')
  const detail = openPage('detail', { id: postId })
  await detail.onShow()
  assert.equal(detail.data.error, '')
  assert.equal(detail.data.post.mine, true)
  const offer = detail.data.post.offer
  assert.equal(offer.pickupNote, point.label)
  assert.equal(offer.remainingQty, initialStock)
  return { postId, offerId: offer.offerId }
}

async function assertStock(offerId, expected, sql) {
  assert.equal((await java.request('GET', '/api/v1/offers/' + offerId)).remainingQty, expected, '住户看到的余量')
  if (sql) {
    assert.match(offerId, /^[0-9a-f-]{36}$/)
    assert.equal(Number(sql("SELECT remaining_qty FROM board.meal_offer WHERE id='" + offerId + "'::uuid")), expected)
  }
}

async function readAdminViews(admin, webUrl, report, evidenceDir) {
  const { postId, orderId, title, pickup } = report
  await admin.goto(webUrl + '/admin/orders')
  await admin.waitForSelector('input[type=search]', { visible: true })
  await admin.type('input[type=search]', orderId)
  await button(admin, '查询')
  await button(admin, '详情', '[data-id="' + orderId + '"]')
  const orderDialog = 'dialog[open]'
  for (const text of [orderId, title, pickup, day + ' · 晚餐', '16.85 × 2 份', '33.70', '待交接', '下单住户'])
    await textAppears(admin, orderDialog, text)
  if (evidenceDir) await admin.screenshot({ path: join(evidenceDir, 'order.png') })

  await admin.goto(webUrl + '/admin/content')
  await admin.waitForSelector('input[type=search]', { visible: true })
  await admin.type('input[type=search]', title)
  await button(admin, '查询')
  await button(admin, '查看详情', '[data-row-id="' + postId + '"]')
  const offerPanel = 'dialog[open] [aria-label="预订报价"]'
  for (const text of [pickup, '5 份', '16.85', day]) await textAppears(admin, offerPanel, text)
  if (evidenceDir) await admin.screenshot({ path: join(evidenceDir, 'inventory.png') })
}

async function acceptance({ javaUrl, webUrl, sql, marker }) {
  const evidenceDir = process.env.SUPPLIER_EVIDENCE_DIR
  const browser = await puppeteer.launch({
    executablePath: process.env.CHROME_PATH || '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome', headless: true
  })
  try {
    if (evidenceDir) await mkdir(evidenceDir, { recursive: true })
    const admin = await browser.newPage()
    await admin.setViewport({ width: 1440, height: 960 })
    await login(admin, webUrl, 'super')
    const pickup = await pickupForTest(admin, webUrl, marker)
    const host = nativeHost(javaUrl)
    await java.loginDev()
    const seller = await java.getMe()
    assert.equal(seller.status, 'approved')
    const title = '双住户联调·香菇鸡肉饭 ' + randomUUID().slice(0, 8)
    const { postId, offerId } = await publish(host, pickup, title)
    host.switchBuyer()
    await java.loginDev()
    const buyer = await java.getMe()
    assert.equal(buyer.status, 'approved')
    assert.equal(buyer.communityId, seller.communityId)
    assert.notEqual(buyer.memberId, seller.memberId)
    const menu = openPage('resident')
    await menu.onShow()
    await menu.selectDate(event({}, day))
    while (!menu.data.offers.some(item => item.offerId === offerId) && menu.data.next && !menu.data.error) await menu.more()
    const meal = menu.data.offers.find(item => item.offerId === offerId)
    assert.equal(meal?.title, title, menu.data.error || '买家菜单查到刚发布的菜品')
    assert.equal(meal.unitPriceFen, unitPriceFen)
    assert.equal(meal.pickupNote, pickup.label)
    await assertStock(offerId, initialStock, sql)
    menu.selectOffer(event({ id: offerId }))
    menu.chooseSlot(event({}, meal.slots.indexOf('dinner')))
    menu.changeQty(event({ delta: 1 }))
    await menu.book()
    assert.equal(host.route, '/pages/chat/index?handoff=1', menu.data.error)
    const chat = openPage('chat', { handoff: '1' })
    await chat.onShow()
    const draft = chat.data.turns[0].draft
    assert.deepEqual([draft.offerId, draft.slot, draft.qty, draft.unitPriceFen, draft.totalFen, draft.pickupNote],
      [offerId, 'dinner', qty, unitPriceFen, qty * unitPriceFen, pickup.label])
    assert.deepEqual((await java.listOrders(draft.draftId)).items, [])
    await assertStock(offerId, initialStock, sql)
    host.dropNextConfirm = true
    await chat.submitOrder(event({ index: 0, draftId: draft.draftId }))
    assert.equal(host.dropNextConfirm, false, 'Java 成功确认后模拟一次回包丢失')
    assert.equal(chat.data.recoverIndex, 0)
    await assertStock(offerId, initialStock - qty, sql)
    await chat.submitOrder(event({ index: 0, draftId: draft.draftId }))
    assert.equal(chat.data.error, '')
    const order = chat.data.turns[0].order
    assert.ok(host.confirmations[0].key)
    assert.deepEqual(host.confirmations, [host.confirmations[0], host.confirmations[0]], '重试须使用相同的键并返回同一张订单')
    assert.equal(order.orderId, host.confirmations[0].orderId)
    const history = (await java.listOrders(draft.draftId)).items
    assert.deepEqual(history.map(row => row.orderId), [order.orderId])
    await assertStock(offerId, initialStock - qty, sql)
    if (sql) {
      const ids = sql("SELECT buyer_id || '|' || seller_id FROM board.meal_order WHERE offer_id='" + offerId + "'::uuid")
      assert.equal(ids, buyer.memberId + '|' + seller.memberId, '数据库的唯一订单应属于这次实际下单和发布的两个住户')
    }
    const report = { mode: marker ? '隔离 PostgreSQL' : '常驻 D001', residentUI: '原生 Page 事件，本机开发住户会话', adminUI: 'Chrome / Vue',
      sellerId: seller.memberId, buyerId: buyer.memberId, postId, offerId, draftId: draft.draftId, orderId: order.orderId,
      title, serviceDate: day, pickupCode: pickup.code, pickup: pickup.label, unitPriceFen, qty, totalFen: order.totalFen,
      stockAtPublish: initialStock, stockAtDraft: initialStock, stockAfterConfirmation: initialStock - qty,
      stockAfterRetry: initialStock - qty, ordersAfterRetry: history.length }
    assert.equal(report.totalFen, qty * unitPriceFen)
    console.info('正在后台核对帖子 %s 和订单 %s', postId, order.orderId)
    await readAdminViews(admin, webUrl, report, evidenceDir)
    if (evidenceDir) await writeFile(join(evidenceDir, 'report.json'), JSON.stringify(report, null, 2) + '\n')
    console.log(JSON.stringify(report, null, 2))
  } finally {
    java.reset()
    delete global.wx
    delete global.Page
    await browser.close()
  }
}

function loopbackOrigin(value) {
  const url = new URL(value)
  assert.ok(url.protocol === 'http:' && ['127.0.0.1', 'localhost'].includes(url.hostname) &&
    !url.username && !url.password && url.href === url.origin + '/', '常驻模式只接受本机 HTTP 根地址')
  return url.origin
}

const args = process.argv.slice(2)
if (!args.length) await withEnvironment(acceptance, { clock: clock.toISOString() })
else {
  assert.deepEqual(args, ['--live-d001'])
  await acceptance({
    javaUrl: loopbackOrigin(process.env.SUPPLIER_JAVA_URL || 'http://127.0.0.1:8080'),
    webUrl: loopbackOrigin(process.env.SUPPLIER_WEB_URL || 'http://127.0.0.1:5173')
  })
}
