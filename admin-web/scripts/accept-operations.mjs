import assert from 'node:assert/strict'
import { randomUUID } from 'node:crypto'
import { mkdir, writeFile } from 'node:fs/promises'
import { join } from 'node:path'
import puppeteer from 'puppeteer-core'
import { button, textAppears, statusAfter, login } from './browser-helpers.mjs'
import { withEnvironment } from './operations-fixture.mjs'
import { verifyMobile } from './verify-mobile.mjs'

const id = suffix => '00000000-0000-4000-8000-' + String(suffix).padStart(12, '0')
const out = process.env.V02_EVIDENCE_DIR
const notes = {posts:'帖子处置补充', comments:'留言处置补充'}
const chrome = process.env.CHROME_PATH ?? '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome'


async function shot(page, filename) {
  if (out) await page.screenshot({ path: join(out, filename) })
}

async function fixtureData({ sql, javaUrl, marker }) {
  const post = sql(`SELECT id FROM board.post WHERE title = '${marker}';`)
  sql(`UPDATE board.post SET subtype='books' WHERE id='${post}';`)
  const comment = sql(`INSERT INTO board.comment (community_id,post_id,author_id,body,visibility,building,room,request_key)
    VALUES ('${id(1)}','${post}','${id(101)}','验收匿名留言','anonymous','验收私有楼栋','验收私有房号','accept') RETURNING id;`)
  sql(`WITH identities AS (
    INSERT INTO board.wx_identity (app_id,openid_hmac)
    SELECT 'qa',encode(sha256(convert_to('synthetic-v02-' || n,'UTF8')),'hex') FROM generate_series(1,23) n
    RETURNING id)
    INSERT INTO board.member (community_id,identity_id,nickname,status,building,source)
    SELECT '${id(1)}',id,'验收入区-' || row_number() OVER (),'pending','验收私有楼栋','direct' FROM identities;`)
  const rejected = sql("SELECT id FROM board.member WHERE nickname = '验收入区-1';")
  async function postAsResident(path, payload, token) {
    const res = await fetch(javaUrl + '/api/v1' + path, {
      method: 'POST', headers: { 'content-type': 'application/json', 'Idempotency-Key': randomUUID(), ...(token && { Authorization: 'Bearer ' + token }) },
      body: payload ? JSON.stringify(payload) : undefined,
    })
    assert.ok(res.ok, path + ' HTTP ' + res.status)
    return res.json()
  }
  const { accessToken } = await postAsResident('/dev/sessions', { persona: 'approved' })
  const draft = await postAsResident('/order-drafts', { offerId: id(301), slot: 'dinner', qty: 2 }, accessToken)
  const order = await postAsResident('/order-drafts/' + draft.draftId + '/confirm', null, accessToken)
  const secondDraft = await postAsResident('/order-drafts', { offerId: id(301), slot: 'lunch', qty: 1 }, accessToken)
  const secondOrder = await postAsResident('/order-drafts/' + secondDraft.draftId + '/confirm', null, accessToken)
  await postAsResident('/orders/' + secondOrder.orderId + '/cancel', null, accessToken)
  return { approved: id(103), rejected, post, comment, order: order.orderId, cancelled: secondOrder.orderId }
}

async function verifyViewer(browser, webUrl) {
  const context = await browser.createBrowserContext()
  const page = await context.newPage()
  try {
    await login(page, webUrl, 'viewer')
    const requests = []
    page.on('request', req => {
      if (/\/api\/v1\/admin\/(orders|metrics\/order-ledger|members|posts|comments)(?:\/|\?|$)/.test(req.url())) requests.push(req.url())
    })
    const navigation = await page.$eval('#ops-nav', n => n.innerText)
    for (const label of ['订单履约', '订单对账本', '住户审核', '帖子与留言']) assert.ok(!navigation.includes(label))
    for (const route of ['orders','ledger','members','content']) {
      await page.goto(webUrl + '/admin/' + route)
      await page.waitForSelector('#role-label')
      assert.equal(await page.$$eval('tr[data-id], tr[data-row-id]', nodes => nodes.length), 0)
    }
    assert.deepEqual(requests, [])
    const code = await page.evaluate(() => fetch('/api/v1/admin/metrics/order-ledger').then(r => r.status))
    assert.equal(code, 403)
    for (const route of ['orders','members','posts','comments']) {
      const status = await page.evaluate(path => fetch('/api/v1/admin/' + path + '?limit=1').then(r => r.status), route)
      assert.equal(status, 403)
    }
  } finally { await context.close() }
}

async function verifyOrders(page, webUrl, data) {
  await page.goto(webUrl + '/admin/orders')
  const row = 'tr[data-id="' + data.order + '"]'
  await page.waitForSelector(row)
  assert.ok((await page.$eval(row, n => n.textContent)).includes('番茄牛腩饭'))
  await button(page, '确认交接', row)
  const route = '/api/v1/admin/orders/' + data.order + '/complete'
  const accepted = await statusAfter(page, 'POST', route, 200, () => button(page, '确认完成交接', '#order-confirm'))
  const request = accepted.request()
  const replay = await page.evaluate(async (path, key, csrf, body) => {
    const res = await fetch(path, { method:'POST', body, headers:{
      'Content-Type':'application/json', 'Idempotency-Key':key, 'X-CSRF-Token':csrf,
    } })
    return { status:res.status, order:(await res.json()).orderId }
  }, route, request.headers()['idempotency-key'], request.headers()['x-csrf-token'], request.postData())
  assert.deepEqual(replay,{status:200,order:data.order})
  await textAppears(page, 'dialog[open] li','已交接')
  await button(page, '关闭','dialog[open]')
  await page.waitForSelector(row, { hidden: true })
  await page.select('#order-status','COMPLETED')
  await button(page, '查询', '.op-filters')
  await page.waitForSelector(row)
  assert.ok(!(await page.$eval(row, n => n.innerText)).includes('确认交接'))
  await button(page, '详情', row)
  await textAppears(page, '.ops-page','已交接')
  await shot(page, 'orders.png')
  await button(page, '关闭','dialog[open]')
  await page.select('#order-status','CANCELLED')
  await button(page, '查询','.op-filters')
  const cancelled = 'tr[data-id="' + data.cancelled + '"]'
  await textAppears(page, cancelled, '已取消')
  assert.ok(!(await page.$eval(cancelled,n => n.innerText)).includes('确认交接'))
}

async function verifyLedger(page, webUrl, env, data) {
  const date = env.sql(`SELECT (submitted_at AT TIME ZONE 'Asia/Shanghai')::date FROM board.meal_order WHERE id='${data.order}';`)
  await page.goto(webUrl + '/admin/ledger')
  await page.waitForSelector('#order-ledger')
  assert.equal(await page.$$eval('#order-ledger tbody tr', rows => rows.length), 7)
  await page.select('[name=orderSource]', 'manual')
  await page.waitForSelector('#order-ledger[data-order-source="manual"]')
  await page.click('[data-range="30"]')
  await page.waitForFunction(() => document.querySelectorAll('#order-ledger tbody tr').length === 30)
  const cells = await page.$$eval('#order-ledger tfoot td', nodes => nodes.map(n => n.firstChild.textContent.trim()))
  assert.deepEqual(cells, ['54.00', '36.00', '0.00', '18.00'])
  await shot(page, 'order-ledger.png')
  await page.setViewport({width:375,height:812})
  const narrow = await page.$eval('#order-ledger .dash-table-scroll', box => {
    const left = () => box.querySelector('tbody th').getBoundingClientRect().left
    const before = left()
    box.scrollLeft = box.scrollWidth
    const fits = document.documentElement.scrollWidth <= window.innerWidth
    return fits && box.scrollLeft > 0 && Math.abs(left() - before) < 1
  })
  assert.ok(narrow, '窄屏仅表格横向滚动，日期列应保持可见')
  await shot(page, 'order-ledger-mobile.png')
  await page.setViewport({width:1360,height:900})
  await page.click('#order-ledger a[href*="day=' + date + '"]')
  await page.waitForSelector('tr[data-id="' + data.order + '"]')
  await page.waitForSelector('tr[data-id="' + data.cancelled + '"]')
  assert.deepEqual(await page.$$eval('.op-filters select', nodes => nodes.map(node => node.value)), ['', 'manual'])
  assert.deepEqual(await page.$$eval('.op-filters input[type=date]', nodes => nodes.map(node => node.value)), [date, date])
  await page.goBack()
  await page.waitForFunction(() => document.querySelectorAll('#order-ledger[data-order-source="manual"] tbody tr').length === 30)
}

async function verifyMembers(page, webUrl, env, data) {
  await page.goto(webUrl + '/admin/members')
  const memberRoute = value => '/api/v1/admin/members/' + value + '/review'
  const row = value => 'tr[data-row-id="' + value + '"]'
  const dialog = '[data-testid=member-dialog][open]'
  const submit = '[data-testid=confirm-review]'
  const rows = 'tr[data-row-id]'
  await page.waitForSelector(rows)
  assert.equal(await page.$$eval(rows,n => n.length),20)
  const first = await page.$$eval(rows,n => n.map(i => i.dataset.rowId))
  await button(page,'下一页','.op-pager')
  await textAppears(page,'.op-pager','第 2 页')
  await page.waitForFunction(selector => document.querySelectorAll(selector).length === 4, {}, rows)
  const second = await page.$$eval(rows,n => n.map(i => i.dataset.rowId))
  assert.equal(new Set([...first,...second]).size,24)
  assert.ok(!(await page.$eval('.op-table', n => n.innerText)).includes('验收私有楼栋'))
  async function findMember(keyword, status) {
    await page.$eval('.op-filters input', n => { n.value=''; n.dispatchEvent(new Event('input',{bubbles:true})) })
    await page.type('.op-filters input',keyword)
    await page.select('.op-filters select',status)
    await button(page,'查询','.op-filters')
  }
  await findMember('待审住户','pending')
  await button(page,'通过申请',row(data.approved))
  await page.waitForSelector(submit, {visible:true})
  env.sql(`UPDATE board.member SET version=version+1 WHERE id='${data.approved}';`)
  await statusAfter(page, 'POST', memberRoute(data.approved), 409, () => page.click(submit))
  await textAppears(page,'.ops-page','重新')
  assert.equal(env.sql(`SELECT status FROM board.member WHERE id='${data.approved}';`),'pending')
  await button(page,'通过申请',row(data.approved))
  await page.waitForSelector(submit, {visible:true})
  await statusAfter(page, 'POST', memberRoute(data.approved), 200, () => page.click(submit))
  await page.waitForSelector(dialog, {hidden:true})
  await findMember('待审住户','approved')
  await button(page,'撤销资格',row(data.approved))
  await page.waitForSelector(dialog + ' textarea')
  assert.equal(await page.$eval(submit,n=>n.disabled),true)
  await page.type(dialog + ' textarea','验收住户迁出')
  await statusAfter(page, 'POST', memberRoute(data.approved), 200, () => page.click(submit))
  await page.waitForSelector(dialog, {hidden:true})
  await findMember('验收入区-1','pending')
  await button(page,'拒绝申请',row(data.rejected))
  await page.waitForSelector(dialog + ' textarea')
  await textAppears(page, dialog,'验收私有楼栋')
  await page.type(dialog + ' textarea','验收资料待补')
  await statusAfter(page, 'POST', memberRoute(data.rejected), 200, () => page.click(submit))
  await page.waitForSelector(dialog, {hidden:true})
  await findMember('验收入区-1','rejected')
  await page.waitForSelector(row(data.rejected))
  await shot(page,'members.png')
}

async function verifyContent(page, webUrl, env, data) {
  await page.goto(webUrl + '/admin/content')
  const row = value => 'tr[data-row-id="' + value + '"]'
  const confirm = 'dialog[open] [data-testid=confirm-action]'
  await page.waitForSelector(row(data.post))
  await textAppears(page, row(data.post), '闲置转让 · 图书')
  await page.type('input[placeholder="搜索标题"]', env.marker)
  await button(page,'查询','.op-filters')
  await page.waitForFunction(() => document.querySelectorAll('tr[data-row-id]').length === 1)
  await shot(page, 'content.png')
  const pinPath = '/api/v1/admin/posts/' + data.post + '/pin'
  const keys = []
  let delivered = 0
  let faultError
  const cookie = (await page.browserContext().cookies()).map(c => c.name + '=' + c.value).join('; ')
  // Deliver the real request to the isolated server, then lose its first response.
  await page.setRequestInterception(true)
  const intercept = async request => {
    if (request.method() !== 'POST' || new URL(request.url()).pathname !== pinPath) return request.continue()
    keys.push(request.headers()['idempotency-key'])
    if (keys.length !== 1) return request.continue()
    try {
      const response = await fetch(env.javaUrl + pinPath, {
        method: 'POST', headers: { ...request.headers(), cookie }, body: request.postData(),
      })
      delivered = response.status
      await response.arrayBuffer()
      await request.abort('failed')
    } catch (e) {
      faultError = e
      await request.abort('failed')
    }
  }
  page.on('request', intercept)
  try {
    await button(page, '置顶', row(data.post))
    await page.waitForSelector(confirm, {visible:true})
    await page.click(confirm)
    await textAppears(page,confirm,'重试')
    if (faultError) throw faultError
    assert.equal(delivered,200)
    await statusAfter(page,'POST',pinPath,200,() => page.click(confirm))
    assert.ok(keys[0] && keys[0] === keys[1], '回包丢失重试须复用原幂等键')
  } finally {
    page.off('request', intercept)
    await page.setRequestInterception(false)
  }
  await textAppears(page,row(data.post),'已置顶')
  await button(page, '取消置顶', row(data.post))
  await page.waitForSelector(confirm, {visible:true})
  await statusAfter(page, 'POST', pinPath, 200, () => page.click(confirm))
  await page.waitForFunction(s => [...(document.querySelector(s)?.querySelectorAll('button') ?? [])].some(b => b.innerText === '置顶'), {}, row(data.post))
  await button(page,'查看留言',row(data.post))
  await textAppears(page,row(data.comment),'匿名住户')
  assert.ok(!(await page.$eval('.op-table',n=>n.innerText)).includes('验收私有'))
  await page.setViewport({width:390,height:844})
  assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= document.documentElement.clientWidth + 1), '窄屏出现整页横向滚动')
  await shot(page,'comments-mobile.png')
  await button(page,'查看详情',row(data.comment))
  await textAppears(page,'dialog[open]',env.marker)
  await textAppears(page,'dialog[open]','闲置转让 · 图书')
  assert.ok(!(await page.$eval('dialog[open]',n=>n.innerText)).includes('验收私有'))
  await button(page,'关闭','dialog[open]')
  async function hide(type, object, label) {
    await button(page,label,row(object))
    await page.waitForSelector('select[name=reasonCode] option[value=PRIVATE_INFO]')
    assert.equal(await page.$eval(confirm,n => n.disabled),true)
    await page.select('select[name=reasonCode]', 'PRIVATE_INFO')
    await page.type('textarea[name=reasonNote]',notes[type])
    await statusAfter(page, 'POST', '/api/v1/admin/' + type + '/' + object + '/hide', 200, () => page.click(confirm))
    await page.waitForSelector('dialog[open]',{hidden:true})
  }
  await hide('comments',data.comment,'隐藏')
  await textAppears(page,row(data.comment),'已隐藏')
  await button(page,'帖子','.page-toolbar')
  await hide('posts',data.post,'下架')
  await textAppears(page,row(data.post),'已下架')
}

async function run(env) {
  const { webUrl, sql, marker } = env
  const data = await fixtureData(env)
  const browser = await puppeteer.launch({executablePath:chrome,headless:true,args:['--disable-dev-shm-usage']})
  try {
    if (out) await mkdir(out, {recursive:true})
    await verifyViewer(browser,webUrl)
    const context = await browser.createBrowserContext()
    const page = await context.newPage()
    const exceptions = []
    page.on('pageerror', e => exceptions.push(e.message))
    page.setDefaultTimeout(10000)
    await page.setViewport({width:1360,height:900})
    await page.goto(webUrl + '/admin/ledger?days=30&source=manual')
    await page.waitForSelector('#username')
    assert.equal(await page.$eval('#username', n => n.value), 'demo-ops')
    await page.type('#password', 'demo-local-only')
    await page.click('#login')
    await page.waitForFunction(() => document.querySelectorAll('#order-ledger[data-order-source="manual"] tbody tr').length === 30)
    assert.equal(new URL(page.url()).pathname, '/admin/ledger')
    console.log('未登录直达对账本，登录后恢复原区间和来源通过')
    const target = await page.evaluate(async keyword => {
      const response = await fetch('/api/v1/admin/posts?q=' + encodeURIComponent(keyword))
      return response.ok ? (await response.json()).items.map(i=>i.title) : []
    }, marker)
    assert.deepEqual(target,[marker],'Vite 必须代理到本轮专用 Java 服务，已中止写操作')
    console.log('观察员菜单、直达权限、Java 读取授权及隔离代理通过')
    await verifyOrders(page,webUrl,data)
    console.log('订单交接、列表筛选与终态通过')
    await verifyLedger(page,webUrl,env,data)
    console.log('订单对账区间、金额、来源及逐日查单通过')
    await verifyMembers(page,webUrl,env,data)
    console.log('住户分页、详情、过期版本、通过、拒绝与撤权通过')
    await verifyContent(page,webUrl,env,data)
    console.log('帖子置顶、同键重试、匿名留言、原因处置及窄屏通过')
    assert.deepEqual(exceptions,[])
    const expected = [['order.complete',data.order,1], ['member.review',data.approved,2],
      ['member.review',data.rejected,1], ['post.pin',data.post,2], ['post.hide',data.post,1], ['comment.hide',data.comment,1]]
    const audit = {}
    for (const [action,object,count] of expected) {
      const found = Number(sql(`SELECT count(*) FROM board.admin_audit WHERE object_id='${object}' AND action='${action}';`))
      assert.equal(found,count,action)
      audit[action] = (audit[action] ?? 0) + found
    }
    assert.equal(sql(`SELECT status FROM board.meal_order WHERE id='${data.order}';`),'COMPLETED')
    assert.equal(sql(`SELECT count(*) FROM board.order_action WHERE order_id='${data.order}' AND to_status='COMPLETED';`),'1')
    assert.equal(sql(`SELECT status FROM board.member WHERE id='${data.approved}';`),'revoked')
    assert.equal(sql(`SELECT status FROM board.member WHERE id='${data.rejected}';`),'rejected')
    assert.equal(sql(`SELECT state||','||(pinned_at IS NULL)::text FROM board.post WHERE id='${data.post}';`),'hidden,true')
    assert.equal(sql(`SELECT hide_reason FROM board.comment WHERE id='${data.comment}';`),'涉及个人隐私：' + notes.comments)
    assert.equal(sql(`SELECT hide_reason FROM board.post WHERE id='${data.post}';`),'涉及个人隐私：' + notes.posts)
    assert.equal(await page.evaluate(() => fetch('/api/v1/admin/audit?limit=1').then(r=>r.status)),403)
    await context.close()
    const supervisor = await browser.createBrowserContext()
    try {
      const auditPage = await supervisor.newPage()
      auditPage.on('pageerror', e => exceptions.push(e.message))
      await verifyMobile(auditPage, webUrl, shot)
      assert.deepEqual(exceptions, [])
      for (const [action,object,count] of expected) {
        const result = await auditPage.evaluate(async (action,object) => {
          const params = new URLSearchParams({objectId:object,action,limit:'20'})
          const response = await fetch('/api/v1/admin/audit?' + params)
          return { status:response.status, entries:(await response.json()).items }
        },action,object)
        assert.equal(result.status,200)
        assert.equal(result.entries.length,count)
        assert.ok(result.entries.every(entry => entry.action === action && entry.objectId === object))
        if (action === 'post.hide' || action === 'comment.hide') {
          assert.equal(result.entries[0].afterSummary.reasonLabel,'涉及个人隐私')
          assert.equal(result.entries[0].reason,action === 'post.hide' ? notes.posts : notes.comments)
        }
      }
    } finally { await supervisor.close() }
    const report = { passed:true, database:'ephemeral PostgreSQL', audit,
      viewerAccess:'四个集合均为 403，未触发自动敏感请求', auditAccess:'运营员 403；超级管理员逐对象核对 8 条记录，处置备注与字典标签分别可查', pagination:'24 条待审分两页，无重复',
      errors:'真实 409、写成功后丢包同键重试', narrowWidth:390, pageErrors:exceptions }
    if (out) await writeFile(join(out,'report.json'), JSON.stringify(report,null,2) + '\n')
    console.log(JSON.stringify(report,null,2))
  } finally { await browser.close() }
}
await withEnvironment(run)
