import assert from 'node:assert/strict'
import { createServer } from 'node:http'
import { once } from 'node:events'
import { randomBytes, randomUUID } from 'node:crypto'
import { createRequire } from 'node:module'
import { mkdir,writeFile } from 'node:fs/promises'
import { join } from 'node:path'
import puppeteer from 'puppeteer-core'
import { login, button, statusAfter } from './browser-helpers.mjs'
import { toggleFlag } from './verify-config.mjs'
import { withEnvironment } from './operations-fixture.mjs'

const mini = createRequire(new URL('../../wechat-miniprogram/miniprogram/app.js', import.meta.url))
const java = mini('./java-client')
const config = mini('./config')
const codes = new Set()
const stubSecret = randomBytes(24).toString('hex')
const stub = createServer((request, response) => {
  const { pathname, searchParams } = new URL(request.url,'http://localhost')
  const accepted = pathname === '/sns/jscode2session' && searchParams.get('appid') === 'i02-browser'
    && searchParams.get('secret') === stubSecret && codes.delete(searchParams.get('js_code'))
  response.setHeader('Content-Type','application/json')
  response.end(JSON.stringify(accepted ? { openid:'fixture-resident',session_key:'fixture-session' } : { errcode:40029 }))
})

const definitions = new Map()
function openPage(name, params) {
  if (!definitions.has(name)) {
    global.Page = definition => definitions.set(name, definition)
    mini('./pages/' + name + '/index')
  }
  const definition = definitions.get(name)
  const page = { ...definition, data:structuredClone(definition.data), setData(patch) { Object.assign(this.data,patch) } }
  page.onLoad(params)
  return page
}

async function verifyResidentFlags({ browser, webUrl, resident, meal, order, routes }) {
  const context = await browser.createBrowserContext()
  try {
    const superAdmin = await context.newPage()
    await login(superAdmin, webUrl, 'super')
    await superAdmin.goto(webUrl + '/admin/flags')

    async function verifyEntries(booking, assistant) {
      await resident.onShow()
      assert.equal(resident.data.error, '')
      assert.equal(resident.data.status, 'approved')
      assert.equal(resident.data.canBook, booking, '预订按钮应读取当前小区的开关')
      assert.equal(resident.data.canChat, assistant, '小帮手按钮应读取当前小区的开关')
      const offer = resident.data.offers.find(item => item.offerId === meal.offerId)
      assert.ok(offer, '关闭预订后仍可查阅菜单')
      assert.equal(offer.remainingQty, meal.remainingQty - order.qty)
      resident.selectOffer({ currentTarget: { dataset: { id: offer.offerId } } })
      assert.equal(resident.data.selected?.offerId ?? null, booking ? meal.offerId : null)
      routes.length = 0
      resident.openChat()
      assert.deepEqual(routes, assistant ? ['/pages/chat/index'] : [])
      if (!booking) {
        await resident.book()
        assert.deepEqual(routes, assistant ? ['/pages/chat/index'] : [])
      }
      if (booking && !assistant) {
        await resident.book()
        assert.equal(resident.data.error, '')
        assert.equal(routes.at(-1), '/pages/chat/index?handoff=1', '客服暂停时仍能手动预订')
      }
      if (!booking && !assistant) {
        resident.openOrders()
        assert.equal(routes.at(-1), '/pages/chat/index?view=orders')
        const history = openPage('chat', { view: 'orders' })
        await history.onShow()
        assert.equal(history.data.error, '')
        assert.equal(history.data.canChat, false)
        const orders = history.data.turns.find(turn => turn.kind === 'orders')?.orders
        assert.ok(orders?.some(item => item.orderId === order.orderId && item.totalFen === order.totalFen),
          '两项开关关闭后仍可从「我的订单」读回同一笔订单')
        history.onUnload()
      }
    }

    await verifyEntries(true, true)
    await toggleFlag(superAdmin, 'booking', false, '验收住户预订入口')
    let bookingDisabled = true
    try {
      await verifyEntries(false, true)
      await toggleFlag(superAdmin, 'assistant', false, '验收住户客服入口')
      try {
        await verifyEntries(false, false)
        await toggleFlag(superAdmin, 'booking', true, '恢复住户预订')
        bookingDisabled = false
        await verifyEntries(true, false)
      } finally {
        await toggleFlag(superAdmin, 'assistant', true, '恢复住户客服')
      }
    } finally {
      if (bookingDisabled) await toggleFlag(superAdmin, 'booking', true, '恢复住户预订')
    }
    await verifyEntries(true, true)
  } finally {
    await context.close()
  }
}

async function acceptance({ javaUrl, webUrl, sql, marker }) {
  const browser = await puppeteer.launch({ executablePath:process.env.CHROME_PATH || '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome',headless:true })
  const out = process.env.I02_EVIDENCE_DIR
  try {
    if (out) await mkdir(out,{recursive:true})
    const admin = await browser.newPage()
    await admin.setViewport({ width:1360,height:900 })
    await login(admin,webUrl,'ops')
    const matches = await admin.evaluate(async q => (await (await fetch('/api/v1/admin/posts?q='+encodeURIComponent(q))).json()).items.map(r=>r.title),marker)
    assert.deepEqual(matches,[marker], 'Vue 代理未连接本轮隔离数据库')
    config.javaBase = javaUrl
    config.communityCode = 'D001'
    const routes = []
    global.wx = {
      getDeviceInfo: () => ({ platform:'devtools' }),
      login({success}) { const code=randomUUID(); codes.add(code); success({code}) },
      navigateTo({url}) { routes.push(url) },
      async request({url,method,header,data,success,fail}) {
        try {
          const res = await fetch(url,{method,headers:header,body:data===undefined ? undefined : JSON.stringify(data)})
          success({ statusCode:res.status,header:Object.fromEntries(res.headers),data:await res.json() })
        } catch (e) { fail({errMsg:e.message}) }
      },
    }
    const resident = openPage('resident',{source:'invite'})
    await resident.onShow()
    assert.equal(resident.data.status,'new',resident.data.error)
    resident.setData({ nickname:'本轮微信住户',building:'3 栋' }); await resident.apply()
    assert.equal(resident.data.status,'pending',resident.data.error)
    const me = await java.getMe()
    await assert.rejects(java.listOffers(), error=>error.status===403)
    await admin.goto(webUrl+'/admin/members')
    const row = '[data-row-id="'+me.memberId+'"]'
    await button(admin,'通过申请',row)
    const dialog = '[data-testid="member-dialog"][open]'
    await admin.waitForSelector(dialog+' [data-testid=confirm-review]')
    if (out) await admin.screenshot({ path:join(out,'vue-approve.png') })
    await statusAfter(admin,'POST','/api/v1/admin/members/'+me.memberId+'/review',200,()=>admin.click('[data-testid=confirm-review]'))
    await resident.refresh()
    assert.equal(resident.data.status,'approved',resident.data.error)
    const meal = resident.data.offers.find(o=>o.title==='番茄牛腩饭')
    assert.ok(meal)
    const stock = () => Number(sql("SELECT remaining_qty FROM board.meal_offer WHERE id='"+meal.offerId+"'::uuid"))
    const before=stock()
    const menuChat = openPage('chat', {})
    await menuChat.onShow()
    const oldOffer = { ...meal, offerId:randomUUID(), serviceDate:'2026-01-14' }
    menuChat.setData({ turns:[{ role:'assistant', offers:[oldOffer, meal] }] })
    menuChat.startBooking({ currentTarget:{ dataset:{ index:0, id:meal.offerId } } })
    menuChat.chooseSlot({ currentTarget:{ dataset:{ slot:'dinner' } } })
    await menuChat.requestDraft()
    assert.equal(menuChat.data.error, '')
    const cardDraft = menuChat.data.turns.at(-1).draft
    assert.equal(cardDraft.offerId, meal.offerId)
    assert.equal(cardDraft.serviceDate, meal.serviceDate)
    assert.equal(cardDraft.qty, 1)
    assert.equal(stock(), before, '选择聊天餐食卡片只生成草稿')
    menuChat.onUnload()
    resident.selectOffer({currentTarget:{dataset:{id:meal.offerId}}})
    resident.chooseSlot({detail:{value:String(meal.slots.indexOf('dinner'))}})
    resident.changeQty({currentTarget:{dataset:{delta:1}}})
    await resident.book()
    assert.equal(routes.at(-1),'/pages/chat/index?handoff=1',resident.data.error)
    const chat = openPage('chat',{handoff:'1'})
    await chat.onShow()
    assert.equal(chat.data.turns[0].draft.totalFen,3600)
    assert.equal(stock(),before)
    assert.equal((await java.listOrders()).items.length,0)
    chat.toggleDrop()
    await chat.submitOrder({currentTarget:{dataset:{index:0}}})
    assert.equal(chat.data.recoverIndex,0)
    await chat.lookupOrder({currentTarget:{dataset:{index:0}}})
    const order=chat.data.turns[0].order
    assert.ok(order.orderId)
    assert.equal((await java.listOrders()).items.length,1)
    const after=stock(); assert.deepEqual([before,after],[7,5])
    await verifyResidentFlags({ browser, webUrl, resident, meal, order, routes })
    assert.equal(stock(),after,'新草稿和查旧单均不扣库存')
    assert.deepEqual((await java.listOrders()).items.map(item=>item.orderId),[order.orderId])
    java.reset()
    const relogin=await java.getMe()
    assert.equal(relogin.memberId,me.memberId); assert.equal(relogin.status,'approved')
    const report = { wechat:'本机一次性 code 替身', residentUI:'原生页面逻辑宿主，wx.request 经真实 HTTP',
      adminUI:'Chrome / Vue 住户审核与超管功能开关',
      residentFlags: { menuVisibleThroughout:true, manualBookingWithChatOff:true, historyWithBothOff:true, restored:true }, membership:['new','pending','approved'], sameIdentityAfterLogin:true,
      draftFen:3600, stockBeforeConfirm:before,stockAfterConfirm:after, ordersAfterRecovery:1 }
    if (out) await writeFile(join(out,'report.json'),JSON.stringify(report,null,2)+'\n')
    console.log(JSON.stringify(report,null,2))
  } finally { java.reset(); delete global.wx; delete global.Page; await browser.close() }
}
stub.listen(0,'127.0.0.1')
await once(stub,'listening')
try {
  await withEnvironment(acceptance,{ backendEnv:{
    SPRING_PROFILES_ACTIVE:'test', WECHAT_APP_ID:'i02-browser',WECHAT_APP_SECRET:stubSecret,
    WECHAT_IDENTITY_HMAC_KEY:randomBytes(32).toString('hex'),
    APP_WECHAT_CODE_SESSION_URL:'http://127.0.0.1:'+stub.address().port+'/sns/jscode2session',
  } })
} finally { await new Promise(resolve=>stub.close(resolve)) }
