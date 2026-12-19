import { mkdir, writeFile } from 'node:fs/promises'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import puppeteer from 'puppeteer-core'

const BASE = 'http://127.0.0.1:5173'
const APP = `${BASE}/admin/`
const JAVA = 'http://127.0.0.1:8080'
const PASSWORD = process.env.ADMIN_PASSWORD ?? 'demo-local-only'
const CHROME = '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome'
const outDir = process.env.ADMIN_EVIDENCE_DIR || path.resolve(path.dirname(fileURLToPath(import.meta.url)), '../../Requirement/协同/质量验收/v01')

const accounts = [
  { username: 'demo-viewer', role: 'viewer', label: '观察员' },
  { username: 'demo-ops', role: 'ops', label: '运营员' },
  { username: 'demo-super', role: 'super', label: '超级管理员' },
]

function shanghaiDay(iso) {
  const parts = new Intl.DateTimeFormat('en-CA', {
    timeZone: 'Asia/Shanghai', year: 'numeric', month: '2-digit', day: '2-digit',
  }).formatToParts(new Date(iso))
  const pick = type => parts.find(item => item.type === type).value
  return `${pick('year')}-${pick('month')}-${pick('day')}`
}

function shiftDay(day, days) {
  const [year, month, date] = day.split('-').map(Number)
  const utc = new Date(Date.UTC(year, month - 1, date))
  utc.setUTCDate(utc.getUTCDate() + days)
  return `${utc.getUTCFullYear()}-${String(utc.getUTCMonth() + 1).padStart(2, '0')}-${String(utc.getUTCDate()).padStart(2, '0')}`
}

function rangeFor(asOf, days) {
  const today = shanghaiDay(asOf)
  return { from: shiftDay(today, 1 - days), to: shiftDay(today, 1) }
}

function formatRate(value) {
  if (value == null || Number.isNaN(value)) return '无数据'
  const scaled = Math.round(value * 1000) / 10
  const text = Number.isInteger(scaled) ? String(scaled) : scaled.toFixed(1)
  return `${text}%`
}

function formatCount(value) {
  return new Intl.NumberFormat('zh-CN').format(value)
}

function assert(condition, message) {
  if (!condition) throw new Error(message)
}

function javaClient() {
  const jar = new Map()
  return async function call(method, urlPath, options = {}) {
    const headers = {}
    if (jar.size) headers.cookie = [...jar].map(([key, value]) => `${key}=${value}`).join('; ')
    if (options.csrf) headers['x-csrf-token'] = options.csrf
    if (options.body !== undefined) headers['content-type'] = 'application/json'
    const response = await fetch(JAVA + urlPath, {
      method,
      headers,
      body: options.body === undefined ? undefined : JSON.stringify(options.body),
    })
    for (const line of response.headers.getSetCookie?.() ?? []) {
      const pair = line.split(';', 1)[0]
      const eq = pair.indexOf('=')
      const key = pair.slice(0, eq)
      const value = pair.slice(eq + 1)
      if (!value) jar.delete(key)
      else jar.set(key, value)
    }
    const text = await response.text()
    return { status: response.status, body: text ? JSON.parse(text) : null }
  }
}

async function javaSession(username) {
  const call = javaClient()
  const csrf = await call('GET', '/api/v1/admin/csrf')
  assert(csrf.status === 200 && csrf.body?.token, 'Java CSRF 失败')
  const login = await call('POST', '/api/v1/admin/session', {
    csrf: csrf.body.token,
    body: { username, password: PASSWORD },
  })
  assert(login.status === 200, `${username} Java 登录失败 ${login.status}`)
  const rotated = await call('GET', '/api/v1/admin/csrf')
  assert(rotated.status === 200 && rotated.body?.token, '登录后 CSRF 失败')
  return { call, me: login.body, csrf: rotated.body.token }
}

async function text(page, selector) {
  return page.$eval(selector, node => node.textContent.trim())
}

async function readWindow(page, root) {
  return page.$eval(root, node => ({
    ready: node.dataset.ready,
    days: node.dataset.days,
    from: node.dataset.from,
    to: node.dataset.to,
    asOf: node.dataset.asOf,
  }))
}

async function waitReady(page, root, days) {
  await page.waitForFunction((selector, expected) => {
    const node = document.querySelector(selector)
    return node?.dataset.ready === 'true' && (!expected || node.dataset.days === expected)
  }, { timeout: 15000 }, root, days ?? null)
  await new Promise(resolve => setTimeout(resolve, 400))
  await page.waitForFunction((selector, expected) => {
    const node = document.querySelector(selector)
    return node?.dataset.ready === 'true' && (!expected || node.dataset.days === expected)
  }, { timeout: 15000 }, root, days ?? null)
}

function allowedHttp(status, pathname) {
  if (status === 404 && (pathname === '/favicon.ico' || pathname.endsWith('/favicon.ico'))) return true
  if (status === 401 && (pathname === '/api/v1/admin/session' || pathname.startsWith('/api/v1/admin/metrics'))) return true
  return false
}

function track(page) {
  const requests = []
  const errors = []
  const httpErrors = []
  const onRequest = request => {
    const url = new URL(request.url())
    if (!url.pathname.startsWith('/api/')) return
    requests.push({
      method: request.method(),
      path: url.pathname + url.search,
      csrf: Boolean(request.headers()['x-csrf-token']),
    })
  }
  page.on('request', onRequest)
  page.on('pageerror', error => errors.push(error.message))
  page.on('console', message => {
    if (message.type() !== 'error') return
    const text = message.text()
    if (text.startsWith('Failed to load resource:')) return
    errors.push(text)
  })
  page.on('response', response => {
    if (response.status() < 400) return
    const url = new URL(response.url())
    httpErrors.push({ status: response.status(), path: url.pathname })
  })
  return {
    requests,
    errors,
    httpErrors,
    stop() {
      page.off('request', onRequest)
    },
  }
}

async function login(page, username) {
  await page.goto(`${APP}login`, { waitUntil: 'domcontentloaded' })
  await page.waitForSelector('#login', { timeout: 15000 })
  await page.click(`[data-account="${username}"]`)
  await page.click('#password', { clickCount: 3 })
  await page.type('#password', PASSWORD)
  await page.click('#login')
  await page.waitForSelector('#board[data-ready="true"]', { timeout: 15000 })
}

async function reconcile(page, root, apiMetrics, apiEvents) {
  const view = await readWindow(page, root)
  const expected = rangeFor(apiMetrics.asOf, Number(view.days))
  assert(view.from === apiMetrics.from && view.to === apiMetrics.to, `${root} 区间与接口不一致 ${view.from} ${view.to}`)
  assert(view.from === expected.from && view.to === expected.to, `${root} 没有按 asOf 的北京时间计算 ${view.days} 天`)
  assert(view.days === String(apiMetrics.daily.length) || apiMetrics.daily.length === Number(view.days), '日明细条数异常')
  assert(apiMetrics.daily.length === Number(view.days), `日明细 ${apiMetrics.daily.length} 条，选择的是 ${view.days} 天`)
  assert(apiEvents.daily.length === apiMetrics.daily.length, '看板和埋点日明细条数不同')
  assert(apiEvents.from === apiMetrics.from && apiEvents.to === apiMetrics.to, '看板和埋点区间不同')
  const orders = await text(page, '[data-metric="submittedOrders"] .kpi-value')
  const qty = await text(page, '[data-metric="submittedQty"] .kpi-value')
  const conversion = await text(page, '[data-metric="draftConversion"] .kpi-value')
  const pending = await text(page, '[data-metric="pendingMembers"] .kpi-value')
  const conversionNote = await text(page, '[data-metric="draftConversion"] .dash-note')
  assert(orders === formatCount(apiMetrics.submittedOrders), `提交订单显示 ${orders}`)
  assert(qty === formatCount(apiMetrics.submittedQty), `预订份数显示 ${qty}`)
  assert(conversion === formatRate(apiMetrics.draftConversion), `转化率显示 ${conversion}，接口 ${apiMetrics.draftConversion}`)
  assert(pending === formatCount(apiMetrics.pendingMembers), `待审显示 ${pending}`)
  assert(conversionNote.includes(formatCount(apiMetrics.convertedDrafts)), '转化分子没有显示')
  assert(conversionNote.includes(formatCount(apiMetrics.createdDrafts)), '转化分母没有显示')
  for (const source of apiMetrics.sources) {
    const figure = await text(page, `[data-source="${source.source}"] .source-figure`)
    const expectedFigure = `${formatCount(source.submittedOrders)} 单 · ${formatRate(source.share)}`
    assert(figure === expectedFigure, `来源 ${source.source} 显示 ${figure}，期望 ${expectedFigure}`)
  }
  const period = await text(page, `${root} .dash-period`)
  assert(period.includes(view.from) && period.includes(shiftDay(view.to, -1)), `期间文案 ${period}`)
  return { orders, qty, conversion, pending, period }
}

function arm(page, decide) {
  return new Promise((resolve, reject) => {
    page.setRequestInterception(true).then(() => {
      page.on('request', request => {
        const verdict = decide(request)
        const done = verdict === 'abort'
          ? request.abort('failed')
          : verdict
            ? request.respond({
              status: verdict.status,
              contentType: 'application/json',
              body: JSON.stringify(verdict.body),
            })
            : request.continue()
        done.catch(() => {})
      })
      resolve()
    }).catch(reject)
  })
}

async function checkFailureModes(browser) {
  const fixtures = {}
  const context = await browser.createBrowserContext()
  const page = await context.newPage()
  await page.setViewport({ width: 1280, height: 900, deviceScaleFactor: 1 })
  try {
    await login(page, 'demo-viewer')
    const gate = { abortDelete: true, abortEvents: false, forbidMetrics: false }
    await arm(page, request => {
      const url = request.url()
      if (gate.abortDelete && request.method() === 'DELETE' && url.includes('/api/v1/admin/session')) return 'abort'
      if (gate.abortEvents && url.includes('/api/v1/admin/metrics/events')) return 'abort'
      if (gate.forbidMetrics && request.method() === 'GET' && url.includes('/api/v1/admin/metrics') && !url.includes('/metrics/events')) {
        return { status: 403, body: { code: 'FORBIDDEN', message: '缺少所需权限' } }
      }
      return null
    })

    await page.click('#logout')
    await page.waitForSelector('#session-notice', { timeout: 8000 })
    const notice = await text(page, '#session-notice')
    assert(notice.includes('退出尚未确认'), `退出失败文案 ${notice}`)
    assert(!page.url().includes('/login'), '退出未确认时离开了管理台')
    assert(await page.$('#board') !== null, '退出未确认时看板被清掉')
    assert(await page.$('#logout') !== null, '退出未确认时不能重试')
    const pendingShot = path.join(outDir, 'logout-unconfirmed.png')
    await page.screenshot({ path: pendingShot })
    gate.abortDelete = false
    await page.click('#logout')
    await page.waitForSelector('#login', { timeout: 10000 })
    await page.reload({ waitUntil: 'domcontentloaded' })
    await page.waitForSelector('#login', { timeout: 10000 })
    assert(await page.$('#board') === null, '确认退出后刷新仍显示看板')
    const gone = await page.evaluate(() => fetch('/api/v1/admin/session', { credentials: 'same-origin', cache: 'no-store' }).then(response => response.status))
    assert(gone === 401, `确认退出后会话 ${gone}`)
    fixtures.logout = { notice, after: gone, screenshot: path.basename(pendingShot) }

    await login(page, 'demo-viewer')
    gate.abortEvents = true
    await page.click('[data-range="30"]')
    await page.waitForFunction(() => {
      const board = document.querySelector('#board')
      const events = document.querySelector('#events')
      return board?.dataset.ready === 'true'
        && board.dataset.days === '30'
        && document.querySelectorAll('[data-metric]').length === 4
        && events?.textContent?.includes('连接失败')
        && !board.querySelector(':scope > .dash-state')
    }, { timeout: 15000 })
    const shown = await readWindow(page, '#board')
    const metrics = await page.evaluate(async (from, to) => {
      const response = await fetch(`/api/v1/admin/metrics?from=${from}&to=${to}`, { credentials: 'same-origin', cache: 'no-store' })
      return response.json()
    }, shown.from, shown.to)
    const orders = await text(page, '[data-metric="submittedOrders"] .kpi-value')
    const pending = await text(page, '[data-metric="pendingMembers"] .kpi-value')
    assert(orders === formatCount(metrics.submittedOrders), `埋点失败后订单变成 ${orders}`)
    assert(pending === formatCount(metrics.pendingMembers), `埋点失败后待审变成 ${pending}`)
    const eventsShot = path.join(outDir, 'events-partial.png')
    await page.screenshot({ path: eventsShot })
    gate.abortEvents = false
    await page.click('#events button')
    await page.waitForSelector('[data-citation="summary"]', { timeout: 15000 })
    await waitReady(page, '#board', '30')
    const recovered = await page.evaluate(async (from, to) => {
      const response = await fetch(`/api/v1/admin/metrics/events?from=${from}&to=${to}`, { credentials: 'same-origin', cache: 'no-store' })
      return response.json()
    }, shown.from, shown.to)
    const summary = await text(page, '[data-citation="summary"]')
    const cited = recovered.daily.reduce((sum, day) => sum + day.citedRuleAnswers, 0)
    const turns = recovered.daily.reduce((sum, day) => sum + day.ruleAnswers, 0)
    const expectedSummary = turns === 0 ? '无数据' : formatRate(cited / turns)
    assert(summary === expectedSummary, `恢复后引用率 ${summary}，期望 ${expectedSummary}`)
    assert(recovered.from === shown.from && recovered.to === shown.to, '恢复后埋点区间变了')
    fixtures.events = { orders, pending, summary, screenshot: path.basename(eventsShot) }

    gate.forbidMetrics = true
    await page.goto(`${APP}daily`, { waitUntil: 'domcontentloaded' })
    await page.waitForFunction(() => {
      const alert = document.querySelector('#daily > .dash-state[role="alert"]')
      return alert?.textContent?.includes('缺少所需权限')
    }, { timeout: 8000 })
    const dailyText = await page.$eval('#daily', node => node.textContent)
    assert(!dailyText.includes('正在读取看板'), '每日明细遇到 403 后仍在加载')
    assert(await page.$('#daily-table') === null, '403 时仍渲染明细表')
    assert(await page.$eval('#role-label', node => node.dataset.role) === 'viewer', '403 时会话被清掉')
    const deniedShot = path.join(outDir, 'daily-forbidden.png')
    await page.screenshot({ path: deniedShot })
    fixtures.dailyForbidden = { screenshot: path.basename(deniedShot) }
  } finally {
    await context.close()
  }
  return fixtures
}

async function main() {
  await mkdir(outDir, { recursive: true })
  const browser = await puppeteer.launch({
    executablePath: CHROME,
    headless: true,
    args: ['--disable-dev-shm-usage'],
  })
  const report = { accounts: [], live: {}, screenshots: [] }
  try {
    const viewerJava = await javaSession('demo-viewer')
    const forbiddenOrders = await viewerJava.call('GET', '/api/v1/admin/orders?limit=1')
    const forbiddenMembers = await viewerJava.call('GET', '/api/v1/admin/members?limit=1')
    assert(forbiddenOrders.status === 403 && forbiddenOrders.body?.code === 'FORBIDDEN', '观察员订单接口应返回 403')
    assert(forbiddenMembers.status === 403 && forbiddenMembers.body?.code === 'FORBIDDEN', '观察员住户接口应返回 403')
    await viewerJava.call('DELETE', '/api/v1/admin/session', { csrf: viewerJava.csrf })
    report.serverPermission = {
      orders: forbiddenOrders.status,
      members: forbiddenMembers.status,
      code: forbiddenOrders.body?.code,
    }

    const baseline = {}
    for (const account of accounts) {
      const context = await browser.createBrowserContext()
      const page = await context.newPage()
      await page.setViewport({ width: 1280, height: 900, deviceScaleFactor: 1 })
      const trace = track(page)
      const item = { username: account.username, role: account.role, requests: [] }
      try {
        if (account.role === 'viewer') {
          await page.goto(`${APP}login`, { waitUntil: 'domcontentloaded' })
          await page.waitForSelector('#login')
          const shot = path.join(outDir, 'login-desktop.png')
          await page.screenshot({ path: shot })
          report.screenshots.push(path.basename(shot))
          await page.click('#password')
          await page.type('#password', 'not-the-password')
          await page.click('#login')
          await page.waitForFunction(() => document.querySelector('#auth-message')?.textContent.includes('账号或密码错误'))
          assert(page.url().includes('/login'), '错误口令后不应进入管理台')
        }
        await login(page, account.username)
        const role = await page.$eval('#role-label', node => node.dataset.role)
        const roleText = await text(page, '#role-label')
        assert(role === account.role, `角色 ${role} 不是 ${account.role}`)
        assert(roleText === account.label, `角色名 ${roleText}`)
        const nav = await page.$$eval('#ops-nav a', nodes => nodes.map(node => node.textContent.trim()))
        const expectedNav = ['运营看板', '每日明细']
        if (account.role !== 'viewer') expectedNav.push('订单履约', '订单对账本', '住户审核', '帖子与留言', '社区规则与客服知识')
        if (account.role === 'super') expectedNav.push('账号与权限', '数据字典', '功能开关', '操作审计')
        assert(JSON.stringify(nav) === JSON.stringify(expectedNav), `导航 ${nav.join(',')}`)
        const visibleCookie = await page.evaluate(() => document.cookie)
        assert(!visibleCookie.includes('NB_ADMIN_SESSION'), '会话 Cookie 对脚本可见')

        const seven = await readWindow(page, '#board')
        const browserApi = await page.evaluate(async (from, to) => {
          const query = `?from=${from}&to=${to}`
          const metrics = await fetch(`/api/v1/admin/metrics${query}`, { credentials: 'same-origin', cache: 'no-store' })
          const events = await fetch(`/api/v1/admin/metrics/events${query}`, { credentials: 'same-origin', cache: 'no-store' })
          return { metrics: await metrics.json(), events: await events.json() }
        }, seven.from, seven.to)
        const card = await reconcile(page, '#board', browserApi.metrics, browserApi.events)
        const direct = await javaSession(account.username)
        const directMetrics = await direct.call('GET', `/api/v1/admin/metrics?from=${seven.from}&to=${seven.to}`)
        assert(directMetrics.status === 200, '直连 Java 看板失败')
        assert(directMetrics.body.submittedOrders === browserApi.metrics.submittedOrders, '代理看板和 Java 原端口不一致')
        assert(directMetrics.body.draftConversion === browserApi.metrics.draftConversion, '转化率代理不一致')
        if (account.role === 'viewer') {
          const filtered = {}
          for (const source of ['agent', 'manual', '']) {
            await page.select('[name=orderSource]', source)
            await waitReady(page, '#board', '7')
            const query = new URLSearchParams({ from: seven.from, to: seven.to })
            if (source) query.set('source', source)
            const expected = await direct.call('GET', '/api/v1/admin/metrics?' + query)
            assert(expected.status === 200, 'Java 来源筛选读取失败')
            await reconcile(page, '#board', expected.body, browserApi.events)
            const eventRequests = trace.requests.filter(row => row.path.startsWith('/api/v1/admin/metrics/events'))
            assert(eventRequests.every(row => !new URL(row.path, BASE).searchParams.has('source')), '活跃统计误传订单来源')
            filtered[source || 'all'] = expected.body.submittedOrders
          }
          assert(filtered.agent + filtered.manual === filtered.all, '手动与智能来源加总与总量不一致')
          item.filteredOrders = filtered
        }
        await direct.call('DELETE', '/api/v1/admin/session', { csrf: direct.csrf })

        await page.click('[data-range="30"]')
        await page.click('[data-range="7"]')
        await waitReady(page, '#board', '7')
        const afterRace = await readWindow(page, '#board')
        assert(afterRace.days === '7', '快速切换后不是最后一次的 7 天')
        assert(afterRace.from === rangeFor(afterRace.asOf, 7).from, '快速切换后区间不是 7 天')

        await page.click('[data-range="30"]')
        await waitReady(page, '#board', '30')
        const thirty = await readWindow(page, '#board')
        const monthApi = await page.evaluate(async (from, to) => {
          const query = `?from=${from}&to=${to}`
          const metrics = await fetch(`/api/v1/admin/metrics${query}`, { credentials: 'same-origin', cache: 'no-store' }).then(response => response.json())
          const events = await fetch(`/api/v1/admin/metrics/events${query}`, { credentials: 'same-origin', cache: 'no-store' }).then(response => response.json())
          return { metrics, events }
        }, thirty.from, thirty.to)
        await reconcile(page, '#board', monthApi.metrics, monthApi.events)
        assert(monthApi.metrics.daily.length === 30, '30 天日明细不是 30 条')

        await page.click('#ops-nav a[href$="/daily"]')
        await waitReady(page, '#daily', '30')
        const rows = await page.$$eval('#daily-table tbody tr', nodes => nodes.length)
        assert(rows === 30, `每日明细表格 ${rows} 行`)
        if (account.role === 'viewer') {
          await page.click('[data-range="7"]')
          await waitReady(page, '#daily', '7')
          const rateCells = await page.$$eval('#daily-table [data-rate]', nodes => nodes.map(node => ({
            kind: node.dataset.rate,
            text: node.textContent.trim(),
          })))
          const empty = rateCells.filter(cell => cell.kind === 'empty')
          const zero = rateCells.filter(cell => cell.kind === 'value' && cell.text === '0%')
          const days = browserApi.events.daily
          assert(rateCells.length === days.length, '日引用率行数与接口不一致')
          for (const [index, day] of days.entries()) {
            const expected = day.ruleAnswers ? day.citedRuleAnswers / day.ruleAnswers : null
            const cell = rateCells[index]
            assert(cell.kind === (expected === null ? 'empty' : 'value') && cell.text === formatRate(expected),
              day.day + ' 引用率与规则答复数量不一致')
          }
          const turns = days.reduce((total, day) => total + day.ruleAnswers, 0)
          const cited = days.reduce((total, day) => total + day.citedRuleAnswers, 0)
          const summary = await text(page, '[data-citation="summary"]')
          assert(summary === formatRate(turns ? cited / turns : null), '每日明细汇总引用率与接口不一致')
          const shot = path.join(outDir, 'daily-desktop-viewer.png')
          await page.screenshot({ path: shot, fullPage: true })
          report.screenshots.push(path.basename(shot))
          report.live = {
            seven: card,
            from: seven.from,
            to: seven.to,
            thirtyDays: monthApi.metrics.daily.length,
            citationEmpty: empty.length,
            citationZero: zero.length,
            summary,
            draftConversion: browserApi.metrics.draftConversion,
            shares: browserApi.metrics.sources.map(source => source.share),
          }
        }

        await page.goto(`${APP}daily`, { waitUntil: 'domcontentloaded' })
        await waitReady(page, '#daily')
        await page.reload({ waitUntil: 'domcontentloaded' })
        await waitReady(page, '#daily')
        assert(page.url().includes('/daily'), '刷新后没有留在每日明细')
        assert(await page.$eval('#role-label', node => node.dataset.role) === account.role, '刷新后角色变了')

        if (account.role === 'viewer') {
          await page.setViewport({ width: 390, height: 844, deviceScaleFactor: 1, isMobile: true })
          await page.goto(`${APP}board`, { waitUntil: 'domcontentloaded' })
          await waitReady(page, '#board', '7')
          assert(await page.$eval('#ops-sidebar', node => getComputedStyle(node).display) === 'none', '窄屏侧栏没有收起')
          assert(await page.$eval('#menu-toggle', node => getComputedStyle(node).display) !== 'none', '窄屏没有菜单按钮')
          await page.click('#menu-toggle')
          assert(await page.$eval('#ops-sidebar', node => getComputedStyle(node).display) === 'flex', '菜单没有展开')
          const shot = path.join(outDir, 'nav-mobile-viewer.png')
          await page.screenshot({ path: shot })
          report.screenshots.push(path.basename(shot))
          await page.click('#ops-nav a[href$="/daily"]')
          await waitReady(page, '#daily')
          assert(await page.$eval('#ops-sidebar', node => getComputedStyle(node).display) === 'none', '选择后菜单没有收起')
          assert(await text(page, 'h1') === '每日明细', '窄屏没有进入每日明细')
          const scroll = await page.$eval('#daily-table', node => ({
            table: node.getBoundingClientRect().width,
            view: document.documentElement.clientWidth,
          }))
          assert(scroll.table > 0, '窄屏表格不可见')
          await page.click('[data-range="30"]')
          await waitReady(page, '#daily', '30')
          assert(await page.$$eval('#daily-table tbody tr', nodes => nodes.length) === 30, '窄屏 30 天表格行数不对')
          await page.setViewport({ width: 1280, height: 900, deviceScaleFactor: 1 })
          const boardShot = path.join(outDir, 'board-desktop-viewer.png')
          await page.goto(`${APP}board`, { waitUntil: 'domcontentloaded' })
          await waitReady(page, '#board')
          await page.screenshot({ path: boardShot })
          report.screenshots.push(path.basename(boardShot))
        } else {
          const shot = path.join(outDir, `board-desktop-${account.role}.png`)
          await page.goto(`${APP}board`, { waitUntil: 'domcontentloaded' })
          await waitReady(page, '#board')
          await page.screenshot({ path: shot })
          report.screenshots.push(path.basename(shot))
        }

        const restricted = trace.requests.filter(request => /\/api\/v1\/admin\/(orders|members|posts|comments|accounts|audit|knowledge|feature-flags|dictionaries|roles)/.test(request.path))
        assert(restricted.length === 0, `${account.role} 发出了受限请求 ${restricted.map(request => request.path).join(' ')}`)
        const posts = trace.requests.filter(request => request.method === 'POST' && request.path.startsWith('/api/v1/admin/session'))
        assert(posts.length >= 1 && posts.every(request => request.csrf), '登录没有带 CSRF')
        assert(trace.requests.filter(request => request.path === '/api/v1/admin/csrf').length >= 2, '登录前后没有重新获取 CSRF')
        item.nav = nav
        item.cards = card
        item.requests = trace.requests.map(request => `${request.method} ${request.path.split('?')[0]}`)
        baseline[account.role] = card

        trace.stop()
        await page.click('#logout')
        await page.waitForSelector('#login', { timeout: 10000 })
        const after = await page.evaluate(() => fetch('/api/v1/admin/metrics', { credentials: 'same-origin', cache: 'no-store' }).then(response => response.status))
        assert(after === 401, `退出后看板返回 ${after}`)
        assert(await page.$('#board') === null, '退出后仍显示上一账号看板')
        item.logout = after
        item.errors = trace.errors
        item.httpErrors = trace.httpErrors
        const unexpectedHttp = trace.httpErrors.filter(entry => !allowedHttp(entry.status, entry.path))
        assert(unexpectedHttp.length === 0, `意外的失败响应 ${unexpectedHttp.map(entry => `${entry.status} ${entry.path}`).join(' | ')}`)
        assert(trace.errors.length === 0, `页面错误 ${trace.errors.join(' | ')}`)
      } finally {
        report.accounts.push(item)
        await context.close()
      }
    }
    assert(baseline.viewer.orders === baseline.ops.orders && baseline.viewer.orders === baseline.super.orders, '三类账号汇总不一致')
    report.fixtures = await checkFailureModes(browser)
    report.ok = true
  } finally {
    await browser.close()
    await writeFile(path.join(outDir, 'report.json'), JSON.stringify(report, null, 2))
  }
  console.log(JSON.stringify({ ok: report.ok, live: report.live, fixtures: report.fixtures, screenshots: report.screenshots, accounts: report.accounts.map(item => ({
    role: item.role,
    logout: item.logout,
    requests: [...new Set(item.requests)],
  })) }, null, 2))
}

main().catch(error => {
  console.error(error)
  process.exit(1)
})
