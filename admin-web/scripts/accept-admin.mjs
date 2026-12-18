import assert from 'node:assert/strict'
import { mkdir, writeFile } from 'node:fs/promises'
import { join } from 'node:path'
import puppeteer from 'puppeteer-core'
import { withEnvironment } from './operations-fixture.mjs'
import { login, button, statusAfter, textAppears } from './browser-helpers.mjs'
import { verifyAccounts } from './verify-accounts.mjs'
import { verifyConfig } from './verify-config.mjs'
import { verifyKnowledge } from './verify-knowledge.mjs'
import { startKnowledgeAgent } from './knowledge-agent.mjs'

const modules = {
  accounts: ['/accounts','/roles'], dictionaries: ['/dictionaries/reason/items','/dictionaries/pickup/items'], flags: ['/feature-flags'],
  knowledge: ['/knowledge'], audit: ['/audit'],
}
const out = process.env.V03_EVIDENCE_DIR

async function verifyAccess(browser, webUrl) {
  for (const role of ['viewer', 'ops']) {
    const context = await browser.createBrowserContext()
    try {
      const page = await context.newPage()
      await login(page, webUrl, role)
      for (const [route, endpoints] of Object.entries(modules)) {
        if (role === 'ops' && route === 'knowledge') continue
        const requested = []
        const track = req => {
          if (endpoints.some(endpoint => new URL(req.url()).pathname.startsWith('/api/v1/admin' + endpoint))) requested.push(req.method())
        }
        page.on('request', track)
        await page.goto(webUrl + '/admin/' + route)
        await textAppears(page, 'main [role="alert"]', '缺少所需权限')
        assert.equal(await page.$('#ops-nav a[href$="/' + route + '"]'), null)
        assert.deepEqual(requested, [], role + ' /' + route)
        page.off('request', track)
        for (const endpoint of endpoints) {
          const status = await page.evaluate(async path => (await fetch('/api/v1/admin' + path)).status, endpoint)
          assert.equal(status, 403, role + ' API ' + endpoint)
        }
      }
      const target = role === 'viewer' ? 'knowledge' : 'dictionaries'
      const account = role === 'viewer' ? 'demo-ops' : 'demo-super'
      if (role === 'viewer') await page.click('.role-help a[href$="/knowledge"]')
      else await page.goto(webUrl + '/admin/dictionaries?type=pickup')
      await button(page, '退出并切换账号')
      await page.waitForSelector('#username')
      assert.equal(await page.$eval('#username', node => node.value), account)
      await page.type('#password', 'demo-local-only')
      await page.click('#login')
      await textAppears(page, 'main', role === 'viewer' ? '新增规则' : '新增取餐点')
      assert.equal(new URL(page.url()).pathname, '/admin/' + target)
      if (role === 'ops') assert.equal(new URL(page.url()).searchParams.get('type'), 'pickup')
    } finally { await context.close() }
  }
  return { viewerDenied: Object.keys(modules), opsDenied: ['accounts','dictionaries','flags','audit'] }
}

async function verifyAudit({ page, webUrl, shot }) {
  await page.goto(webUrl + '/admin/audit')
  const table = '.audit-table'
  const rows = table + ' tbody tr'
  await page.waitForSelector(rows)
  const snapshot = await page.evaluate(async () => (await fetch('/api/v1/admin/audit?limit=20')).json())
  assert.equal(snapshot.items.length, 20)
  const readIds = () => page.$$eval('[data-audit-id]', nodes => nodes.map(n => n.dataset.auditId))
  const first = await readIds()
  assert.deepEqual(first, snapshot.items.map(item => item.auditId))
  await button(page, '下一页')
  await textAppears(page, '.op-pager', '第 2 页')
  await page.waitForSelector(rows)
  const second = await readIds()
  assert.ok(second.every(id => !first.includes(id)))
  await button(page, '上一页')
  await page.waitForSelector('[data-audit-id="' + first[0] + '"]')
  await page.select('.op-filters select:first-of-type', 'knowledge.withdraw')
  await statusAfter(page, 'GET', '/api/v1/admin/audit', 200, () => button(page, '查询'))
  await page.waitForFunction(sel => document.querySelectorAll(sel).length === 1, {}, rows)
  const itemId = (await readIds())[0]
  const row = await page.evaluate(async () => (await (await fetch('/api/v1/admin/audit?action=knowledge.withdraw')).json()).items[0])
  assert.equal(itemId, row.auditId)
  await button(page, '查看详情', rows)
  for (const field of ['actorId', 'objectId', 'traceId', 'reason']) await textAppears(page, '.audit-dialog', row[field])
  const changes = await page.$$eval('.audit-dialog tbody tr', rows =>
    Object.fromEntries(rows.map(tr => [...tr.cells].map(cell => cell.textContent.trim())).map(([label, ...values]) => [label, values])))
  assert.deepEqual(changes['状态'], ['published', 'withdrawn'])
  assert.deepEqual(changes['发布版本'], ['2', '—'])
  assert.deepEqual(changes['版本'], [String(row.beforeSummary.version), String(row.afterSummary.version)])
  const localTime = new Date(Date.parse(row.occurredAt) + 8 * 3600000).toISOString().slice(0, 16).replace('T', ' ')
  await textAppears(page, '.audit-dialog', localTime + '（北京时间）')
  await page.setViewport({ width: 390, height: 844 })
  await shot(page, 'audit-mobile.png')
  assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth))
  await button(page, '关闭', '.audit-dialog')
  await page.setViewport({ width: 1360, height: 900 })
  const inputs = await page.$$('.op-filters input')
  await inputs[0].type(row.objectId)
  await inputs[1].type(row.actorId)
  await page.select('.op-filters label:nth-child(2) select', 'knowledge')
  await page.$$eval('.op-filters input[type=date]', els => els.forEach(el => {
    el.value = '2026-01-15'
    el.dispatchEvent(new Event('input', { bubbles: true }))
  }))
  const match = await statusAfter(page, 'GET', '/api/v1/admin/audit', 200, () => button(page, '查询'))
  const params = new URL(match.url()).searchParams
  for (const [key,val] of Object.entries({ from: '2026-01-15', to: '2026-01-16', actorId: row.actorId, objectId: row.objectId, objectType: 'knowledge' })) assert.equal(params.get(key),val)
  await page.waitForSelector('[data-audit-id="' + itemId + '"]')
  await button(page, '重置')
  await page.waitForSelector('[data-audit-id="' + first[0] + '"]')
  await shot(page, 'audit.png')
  return { firstPage: first.length, secondPage: second.length, matchedAction: row.action,
    filters: ['日期','操作者','对象类型','对象编号','动作'], detail: '原因、前后摘要与追踪编号已核对' }
}

async function run(env) {
  const browser = await puppeteer.launch({ executablePath: process.env.CHROME_PATH || '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome', headless: true })
  const errors = []
  try {
    if (out) await mkdir(out, { recursive: true })
    const shot = async (page, name) => { if (out) await page.screenshot({ path: join(out, name) }) }
    browser.on('targetcreated', async target => {
      const p = await target.page()
      p?.on('pageerror', error => errors.push(error.message))
    })
    const access = await verifyAccess(browser, env.webUrl)
    const page = await browser.newPage()
    await page.setViewport({ width: 1360, height: 900 })
    await login(page, env.webUrl, 'super')
    const marker = await page.evaluate(async q => (await (await fetch('/api/v1/admin/posts?q=' + encodeURIComponent(q))).json()).items.map(row => row.title), env.marker)
    assert.deepEqual(marker, [env.marker], 'Vue 代理未连接本轮独立数据库')
    const context = { ...env, browser, page, shot }
    const report = { access }
    for (const [name, check] of Object.entries({ knowledge:verifyKnowledge, config:verifyConfig, accounts:verifyAccounts, audit:verifyAudit })) {
      report[name] = await check(context)
      console.log(name + ' 通过')
    }
    assert.deepEqual(errors, [])
    report.pageErrors = errors
    report.modelProvider = 'mock'
    report.indexBackend = process.env.AGENT_TEST_VECTORS === '1' ? 'Python Agent / SQLite + BGE' : 'Python Agent / SQLite'
    if (out) await writeFile(join(out, 'report.json'), JSON.stringify(report, null, 2) + '\n')
    console.log(JSON.stringify(report, null, 2))
  } finally { await browser.close() }
}

await withEnvironment(run, { prepareAgent: startKnowledgeAgent })
