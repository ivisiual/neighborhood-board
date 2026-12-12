import assert from 'node:assert/strict'
import { execFileSync } from 'node:child_process'
import { mkdir, readFile, writeFile } from 'node:fs/promises'
import { join } from 'node:path'
import { setTimeout as delay } from 'node:timers/promises'
import puppeteer from 'puppeteer-core'
import { login } from './browser-helpers.mjs'
import { withEnvironment } from './operations-fixture.mjs'
import { mini, openPage } from './wechat-page-fixture.mjs'

const java = mini('./java-client')
const day = new Intl.DateTimeFormat('sv-SE', { timeZone: 'Asia/Shanghai' }).format(new Date())
const uuid = /^[a-f0-9]{8}(-[a-f0-9]{4}){3}-[a-f0-9]{12}$/i
const expected = { board_view: 3, post_view: 2, agent_open: 2 }
const dauNames = "'board_view','post_published','comment_created','order_draft_created','order_submitted','order_cancelled','order_completed'"

async function until(read, message) {
  const stop = Date.now() + 10000
  do {
    const value = await read()
    if (value) return value
    await delay(40)
  } while (Date.now() < stop)
  throw Error(message)
}

function hostFor(javaUrl) {
  const config = mini('./config')
  config.javaBase = javaUrl
  config.communityCode = 'D001'
  config.localTestResident = true
  const storage = new Map()
  const credentials = new Map()
  const networkListeners = new Set()
  const host = { persona: 'seller', attempts: [], fault: '', connected: true }
  host.network = connected => {
    host.connected = connected
    for (const listener of networkListeners) listener({ isConnected: connected, networkType: connected ? 'wifi' : 'none' })
  }
  global.wx = {
    getDeviceInfo: () => ({ platform: 'devtools' }),
    getAccountInfoSync: () => ({ miniProgram: { envVersion: 'develop' } }),
    getStorageSync: key => structuredClone(storage.get(key)),
    setStorageSync: (key, value) => storage.set(key, structuredClone(value)),
    removeStorageSync: key => storage.delete(key),
    onNetworkStatusChange: listener => networkListeners.add(listener),
    getNetworkType: ({ success }) => success({ networkType: host.connected ? 'wifi' : 'none' }),
    async request({ url, method, header, data, responseType, success, fail }) {
      try {
        const { origin, pathname } = new URL(url)
        assert.equal(origin, javaUrl)
        const batch = pathname === '/api/v1/events/batch'
        const events = batch ? structuredClone(data.events) : []
        const persona = batch ? credentials.get(header.Authorization) : host.persona
        if (batch) assert.ok(persona, '埋点必须携带登录接口签发的住户凭据')
        if (!host.connected || (batch && host.fault === 'upstream')) {
          if (batch) host.attempts.push({ persona, events, outcome: '未送达' })
          return fail({ errMsg: 'request:fail 网络不可用' })
        }
        if (pathname === '/api/v1/dev/sessions') data = { persona }
        const response = await fetch(url, { method, headers: header, body: data === undefined ? undefined : JSON.stringify(data) })
        const body = responseType === 'arraybuffer' ? await response.arrayBuffer() : await response.json()
        if (pathname === '/api/v1/dev/sessions' && response.ok) credentials.set('Bearer ' + body.accessToken, persona)
        if (batch) {
          if (!response.ok) throw Error('事件接口 HTTP ' + response.status + ': ' + JSON.stringify(body))
          const lost = host.fault === 'downstream'
          host.attempts.push({ persona, events, outcome: lost ? '回包丢失' : '收到回执', receipt: body })
          if (lost) return fail({ errMsg: 'request:fail 服务端已接收，本机未收到回包' })
        }
        success({ statusCode: response.status, header: Object.fromEntries(response.headers), data: body })
      } catch (error) { fail({ errMsg: error.message }) }
    }
  }
  global.App = app => { host.app = app }
  mini('./app')
  host.app.onLaunch()
  host.app.onShow?.()
  return host
}

function dayPredicate(asOf) {
  const instant = new Date(asOf).toISOString()
  return `community_id=(SELECT id FROM board.community WHERE code='D001')
      AND (occurred_at AT TIME ZONE 'Asia/Shanghai')::date=DATE '${day}'
      AND occurred_at <= '${instant}' AND received_at <= '${instant}'`
}

function tally(sql, asOf) {
  const result = sql(`WITH visible AS (SELECT name,actor_key,source FROM board.business_event WHERE ${dayPredicate(asOf)}),
      grouped AS (SELECT name,count(*) AS n FROM visible GROUP BY name)
    SELECT json_build_object(
      'counts',coalesce((SELECT json_object_agg(name,n) FROM grouped),'{}'::json),
      'actors',coalesce((SELECT json_agg(DISTINCT actor_key) FROM visible WHERE source<>'admin' AND name IN (${dauNames})),'[]'::json))`)
  return JSON.parse(result)
}

// The rendered Vue table totals are for its selected period. Select exactly the Shanghai day in both fields.
async function dailySnapshot(page, webUrl, sql, screenshot) {
  await page.goto(webUrl + '/admin/daily')
  await page.waitForSelector('#daily[data-ready=true] #events .dash-card')
  await page.click('[data-range=custom]')
  await page.$$eval('#custom-dates input', (inputs, day) => {
    for (const input of inputs) {
      input.value = day
      input.dispatchEvent(new Event('input', { bubbles: true }))
    }
  }, day)
  const [response] = await Promise.all([
    page.waitForResponse(r => {
      const u = new URL(r.url())
      return u.pathname === '/api/v1/admin/metrics/events' && u.searchParams.get('from') === day
    }),
    page.click('#custom-dates button[type=submit]')
  ])
  assert.equal(response.status(), 200)
  const api = await response.json()
  assert.deepEqual(api.daily.map(row => row.day), [day])
  const apiCounts = Object.fromEntries(api.counts.map(row => [row.name, row.count]))
  await page.waitForSelector('#daily[data-ready=true][data-days=custom] #events .dash-card')
  const ui = await page.evaluate(() => {
    const number = value => Number(value.replaceAll(',', ''))
    const rows = [...document.querySelectorAll('#daily-table tbody tr')]
    const totals = [...document.querySelectorAll('.event-counts tbody tr')].map(row =>
      [row.cells[0].innerText.trim(), number(row.cells[2].innerText)])
    return { days: rows.map(row => row.cells[0].innerText), dau: number(rows[0].cells[3].innerText), counts: Object.fromEntries(totals) }
  })
  const db = tally(sql, api.asOf)
  assert.deepEqual(ui.days, [day])
  assert.deepEqual(ui.counts, apiCounts)
  assert.deepEqual(ui.counts, db.counts)
  assert.equal(ui.dau, api.daily[0].activeMembers)
  assert.equal(ui.dau, db.actors.length)
  if (screenshot) await page.screenshot({ path: screenshot, fullPage: true })
  return { asOf: api.asOf, counts: ui.counts, dau: ui.dau, actors: db.actors }
}

function countRows(sql, ids) {
  assert.ok(ids.length && ids.every(id => uuid.test(id)))
  return JSON.parse(sql(`SELECT coalesce(json_agg(json_build_object('id', event_id,'name',name,'actor',actor_key)), '[]'::json)
      FROM board.business_event WHERE source='miniapp' AND community_id=(SELECT id FROM board.community WHERE code='D001')
      AND event_id IN (${ids.map(id => "'" + id + "'").join(',')})`))
}

async function journey(host, sql) {
  function records(name, persona, outcome) {
    return host.attempts.filter(a => a.persona === persona && a.outcome === outcome)
      .flatMap(a => a.events.filter(e => e.name === name))
  }
  const acknowledgements = (name, persona, number) => until(() => {
    const ids = new Set(records(name, persona, '收到回执').map(e => e.eventId))
    return ids.size >= number
  }, persona + ' 未收到 ' + name + ' 的回执')
  async function recover(name, outcome, shouldExist) {
    const event = await until(() => records(name, 'seller', outcome).at(-1), name + ' 没有触发 ' + outcome)
    assert.equal(countRows(sql, [event.eventId]).length, shouldExist ? 1 : 0)
    host.network(false)
    host.fault = ''
    host.network(true)
    await until(() => records(name, 'seller', '收到回执').some(e => e.eventId === event.eventId),
      '恢复网络后未重发同一 ' + name)
    assert.equal(countRows(sql, [event.eventId]).length, 1)
    return event.eventId
  }
  await java.loginDev()
  const seller = await java.getMe()
  assert.equal(seller.status, 'approved')
  const board = openPage('board')
  await board.onShow()
  const postId = board.data.items[0]?.id
  assert.ok(uuid.test(postId), board.data.error || '大厅需要一条真实可见帖子')
  await acknowledgements('board_view', 'seller', 1)
  await board.reload()
  board.onHide()
  const detail = openPage('detail', { id: postId })
  host.fault = 'upstream'
  await detail.onShow()
  assert.equal(detail.data.post?.id, postId, detail.data.error)
  const unsent = await recover('post_view', '未送达', false)
  await detail.refresh()
  detail.onHide()
  host.fault = 'downstream'
  await board.onShow()
  const unacknowledged = await recover('board_view', '回包丢失', true)
  assert.ok(host.attempts.some(a => a.outcome === '收到回执' && a.receipt.duplicates > 0 && a.events.some(e => e.eventId === unacknowledged)))
  board.onHide()
  const chat = openPage('chat')
  await chat.onShow()
  assert.equal(chat.data.canChat, true, chat.data.accessError)
  await acknowledgements('agent_open', 'seller', 1)
  chat.onHide?.()
  chat.onUnload()
  java.reset()
  host.persona = 'approved'
  await java.loginDev()
  const buyer = await java.getMe()
  assert.equal(buyer.status, 'approved')
  assert.equal(seller.communityId, buyer.communityId)
  assert.notEqual(seller.memberId, buyer.memberId)
  for (const [route, event, params] of [['board','board_view',{}], ['detail','post_view',{ id: postId }], ['chat','agent_open',{}]]) {
    const page = openPage(route, params)
    await page.onShow()
    await acknowledgements(event, 'approved', 1)
    page.onHide?.()
    page.onUnload?.()
  }
  return { unsent, unacknowledged, postId }
}

function browserOrigin(value) {
  const url = new URL(value)
  assert.ok(url.protocol === 'http:' && ['localhost','127.0.0.1'].includes(url.hostname) && url.href === url.origin + '/')
  return url.origin
}
async function localReadOnlySql() {
  const local = await readFile(new URL('../../idea-app/.env.local.properties', import.meta.url), 'utf8')
  const settings = Object.fromEntries(local.split(/\r?\n/).filter(line => line.startsWith('spring.datasource.')).map(line => {
    const split = line.indexOf('=')
    return [line.slice(0, split), line.slice(split + 1).trim()]
  }))
  const db = new URL(settings['spring.datasource.url'].replace(/^jdbc:/, ''))
  assert.ok(db.protocol === 'postgresql:' && ['localhost', '127.0.0.1'].includes(db.hostname) && db.pathname === '/neighborhood_dev')
  const env = { ...process.env, PGHOST: db.hostname, PGPORT: db.port || '5432', PGDATABASE: db.pathname.slice(1),
    PGUSER: settings['spring.datasource.username'], PGPASSWORD: settings['spring.datasource.password'],
    PGOPTIONS: '-c default_transaction_read_only=on', PGCLIENTENCODING: 'UTF8' }
  return statement => execFileSync(process.env.PG_BIN ? join(process.env.PG_BIN,'psql') : 'psql',
    ['-XqAt', '-v', 'ON_ERROR_STOP=1'], { env, input: statement, encoding: 'utf8' }).trim()
}

async function accept({ javaUrl, webUrl, sql, marker }) {
  const dir = process.env.EVENT_EVIDENCE_DIR
  if (dir) await mkdir(dir, { recursive: true })
  const browser = await puppeteer.launch({ executablePath: process.env.CHROME_PATH || '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome', headless: true })
  try {
    const admin = await browser.newPage()
    await admin.setViewport({ width: 1440, height: 980 })
    await login(admin, webUrl, 'viewer')
    const before = await dailySnapshot(admin, webUrl, sql)
    const host = hostFor(javaUrl)
    const { unsent, unacknowledged, postId } = await journey(host, sql)
    const unique = new Map()
    for (const { events, persona } of host.attempts) for (const event of events) {
      if (unique.has(event.eventId)) assert.deepEqual(unique.get(event.eventId), { event, persona }, '重试应沿用整个事件与原住户')
      unique.set(event.eventId, { event, persona })
      assert.equal(event.postId, event.name === 'post_view' ? postId : undefined)
    }
    const ledger = countRows(sql, [...unique.keys()])
    const measured = {}
    const actors = { approved: new Set(), seller: new Set() }
    for (const row of ledger) {
      const original = unique.get(row.id)
      assert.equal(row.name, original.event.name)
      actors[original.persona].add(row.actor)
      measured[row.name] = (measured[row.name] || 0) + 1
    }
    assert.equal(ledger.length, unique.size)
    assert.deepEqual(measured, expected)
    assert.equal(actors.seller.size, 1)
    assert.equal(actors.approved.size, 1)
    const participants = new Set([...actors.seller, ...actors.approved])
    assert.equal(participants.size, 2, '数据库应记录两位不同的住户')
    // Java's metrics read cutoff is truncated to seconds, while client event times include milliseconds.
    if (!marker) await delay(1100)
    const after = await dailySnapshot(admin, webUrl, sql, dir && join(dir,'daily.png'))
    const newlyActive = [...participants].filter(id => !before.actors.includes(id)).length
    assert.ok([...participants].every(actor => after.actors.includes(actor)))
    const otherNew = after.actors.filter(id => !before.actors.includes(id) && !participants.has(id)).length
    assert.equal(after.dau - before.dau, newlyActive + otherNew)
    if (marker) assert.equal(newlyActive, 2)
    const otherEvents = {}
    for (const [name, n] of Object.entries(expected)) {
      otherEvents[name] = (after.counts[name] || 0) - (before.counts[name] || 0) - n
      assert.ok(otherEvents[name] >= 0)
      if (marker) assert.equal(otherEvents[name], 0)
    }
    function totals(snapshot) { return { asOf: snapshot.asOf, counts: snapshot.counts, dau: snapshot.dau } }
    const sent = host.attempts.filter(a => a.receipt)
    const acceptedEvents = sent.reduce((n, a) => n + a.receipt.accepted, 0)
    const duplicates = sent.reduce((n, a) => n + a.receipt.duplicates, 0)
    assert.equal(acceptedEvents, ledger.length)
    const report = { mode: marker ? '隔离 PostgreSQL' : '常驻 D001', day, timezone: 'Asia/Shanghai', postId, participants: participants.size,
      checkedValues: ['Vue 每日明细页面', 'Java /api/v1/admin/metrics/events', 'PostgreSQL board.business_event'],
      serverAcceptedEvents: acceptedEvents, duplicateDeliveries: duplicates,
      requestsNotDelivered: host.attempts.filter(a => a.outcome === '未送达').length,
      responsesLost: sent.filter(a => a.outcome === '回包丢失').length,
      eventsFromThisRun: measured, otherEventIncrements: otherEvents, newlyActiveParticipants: newlyActive,
      newActiveOtherResidents: otherNew, before: totals(before), after: totals(after),
      retry: { notDeliveredThenRecovered: unsent, committedThenResponseLost: unacknowledged },
      attempts: host.attempts.map(({persona, outcome, events, receipt}) => ({
        persona, outcome, eventIds: events.map(e => e.eventId), ...(receipt ? {receipt} : {})
      })) }
    if (dir) await writeFile(join(dir,'report.json'), JSON.stringify(report,null,2) + '\n')
    console.log(JSON.stringify(report,null,2))
  } finally {
    java.reset()
    delete global.Page
    delete global.App
    delete global.wx
    await browser.close()
  }
}

const args = process.argv.slice(2)
if (!args.length) {
  // The fixture freezes Java time. End-of-day keeps events generated during the test inside the same reporting day.
  await withEnvironment(accept, { clock: day + 'T23:59:59+08:00' })
} else {
  assert.deepEqual(args, ['--live-d001'])
  await accept({ javaUrl: browserOrigin(process.env.EVENT_JAVA_URL || 'http://127.0.0.1:8080'),
    webUrl: browserOrigin(process.env.EVENT_WEB_URL || 'http://127.0.0.1:5173'), sql: await localReadOnlySql() })
}
