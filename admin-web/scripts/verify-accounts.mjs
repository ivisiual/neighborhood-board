import assert from 'node:assert/strict'
import { button, login, statusAfter, textAppears } from './browser-helpers.mjs'

const accounts = '/api/v1/admin/accounts'
const roles = '/api/v1/admin/roles'

async function editAccount(page, id, change) {
  await button(page, '编辑账号', '[data-account-id="' + id + '"]')
  const dialog = await page.waitForSelector('.account-dialog[open]')
  if (change.role) await page.select('.account-dialog select[name="role"]', change.role)
  if (change.enabled !== undefined) await page.select('.account-dialog select[name="enabled"]', String(change.enabled))
  await page.type('.account-dialog textarea', change.reason)
  const result = await statusAfter(page, 'PATCH', accounts + '/' + id, 200,
    () => button(page, '确认变更', '.account-dialog'))
  const saved = await result.json()
  await page.waitForSelector('.account-dialog[open]', { hidden: true })
  await textAppears(page, 'main [role="status"]', '原有登录会话已失效')
  await dialog.dispose()
  return saved
}

async function verifyMatrix(page) {
  const response = await statusAfter(page, 'GET', roles, 200, () => button(page, '角色权限'))
  const serverRoles = (await response.json()).items
  await page.waitForSelector('.matrix [data-permission="accounts.write"]')
  const matrix = await page.$$eval('.matrix [data-permission]', rows => Object.fromEntries(rows.map(row => [
    row.dataset.permission,
    [...row.querySelectorAll('[data-role]')].filter(cell => cell.textContent.trim() === '已授予')
      .map(cell => cell.dataset.role).sort(),
  ])))
  const expected = {}
  for (const role of serverRoles) {
    for (const permission of role.permissions) (expected[permission] ??= []).push(role.role)
  }
  for (const entries of Object.values(expected)) entries.sort()
  assert.deepEqual(matrix, expected)
  assert.deepEqual(matrix['accounts.write'], ['super'])
  assert.deepEqual(matrix['metrics.read'], ['ops', 'super', 'viewer'])
  return Object.keys(matrix).length
}

export async function verifyAccounts({ page, browser, webUrl, sql, shot }) {
  // These disposable rows exercise real cursor paging without touching the three seeded logins.
  sql(`WITH identities AS (
    INSERT INTO board.wx_identity (app_id, openid_hmac)
      SELECT 'v03-accounts', encode(sha256(convert_to('v03-user-' || n, 'UTF8')), 'hex') FROM generate_series(1,21) n
      RETURNING id
    ), members AS (
    INSERT INTO board.member (community_id, identity_id, nickname, status, building, source)
      SELECT (SELECT community_id FROM board.admin_account WHERE login_name='demo-super'), id,
        '验收账号-' || row_number() OVER (), 'approved', '验收楼栋', 'direct' FROM identities
      RETURNING community_id,id,nickname
    )
    INSERT INTO board.admin_account (community_id,member_id,login_name,display_name,password_hash,role)
    SELECT community_id,id,'v03-test-' || row_number() OVER (),nickname,
      (SELECT password_hash FROM board.admin_account WHERE login_name='demo-viewer'), 'viewer' FROM members;`)

  await page.goto(webUrl + '/admin/accounts')
  await page.waitForSelector('tr[data-account-id]')
  const firstPage = await page.$$eval('tr[data-account-id]', rows => rows.map(row => row.dataset.accountId))
  const view = await page.evaluate(async path => (await (await fetch(path + '?q=demo-')).json()).items, accounts)
  const viewer = view.find(a => a.username === 'demo-viewer')
  const self = view.find(a => a.username === 'demo-super')
  assert.ok(viewer && self)
  assert.equal(await page.$('[data-account-id="' + self.accountId + '"] button'), null)

  const protection = await page.evaluate(async ({ path, version }) => {
    const csrf = await (await fetch('/api/v1/admin/csrf')).json()
    const res = await fetch(path, { method: 'PATCH', headers: { 'Content-Type': 'application/json',
      'X-CSRF-Token': csrf.token, 'Idempotency-Key': crypto.randomUUID() },
      body: JSON.stringify({ enabled: false, reason: '验收唯一超管保护', version }) })
    return { status: res.status, code: (await res.json()).code }
  }, { path: accounts + '/' + self.accountId, version: self.version })
  assert.deepEqual(protection, { status: 422, code: 'VALIDATION_ERROR' })
  assert.equal(sql("SELECT count(*) FROM board.admin_account WHERE role='super' AND enabled"), '1')

  await button(page, '下一页', '[aria-label="账号列表分页"]')
  await textAppears(page, '.op-pager', '第 2 页')
  await page.waitForSelector('tr[data-account-id]')
  const secondPage = await page.$$eval('tr[data-account-id]', rows => rows.map(row => row.dataset.accountId))
  assert.equal(firstPage.length, 20)
  assert.equal(new Set([...firstPage, ...secondPage]).size, 24)
  await page.type('[name=query]', 'demo-')
  await statusAfter(page, 'GET', accounts, 200, () => button(page, '查询'))
  await textAppears(page, '.op-pager', '第 1 页')
  await page.waitForFunction(() => document.querySelectorAll('tr[data-account-id]').length === 3)
  await shot(page, 'accounts.png')

  const permissionCount = await verifyMatrix(page)
  await shot(page, 'role-permissions.png')
  await button(page, '管理账号')
  const other = await browser.createBrowserContext()
  try {
    const oldPage = await other.newPage()
    await login(oldPage, webUrl, 'viewer')
    const upgraded = await editAccount(page, viewer.accountId, { role: 'ops', reason: '验收新增运营职责' })
    assert.equal(upgraded.role, 'ops')
    assert.equal(await oldPage.evaluate(async () => (await fetch('/api/v1/admin/session')).status), 401)
    await oldPage.reload()
    await oldPage.waitForSelector('#login')
    await login(oldPage, webUrl, 'viewer')
    await textAppears(oldPage, '#role-label', '运营员')
    assert.equal(await oldPage.evaluate(async () => (await fetch('/api/v1/admin/accounts')).status), 403)

    const disabled = await editAccount(page, viewer.accountId, { enabled: false, reason: '验收暂停值班' })
    assert.equal(disabled.enabled, false)
    assert.equal(await oldPage.evaluate(async () => (await fetch('/api/v1/admin/session')).status), 401)
    await oldPage.goto(webUrl + '/admin/login')
    await oldPage.click('[data-account=demo-viewer]')
    await oldPage.type('#password', 'demo-local-only')
    await statusAfter(oldPage, 'POST', '/api/v1/admin/session', 401, () => oldPage.click('#login'))
    await page.select('[name=statusFilter]', 'false')
    await page.select('[name=roleFilter]', 'ops')
    await statusAfter(page, 'GET', accounts, 200, () => button(page, '查询'))
    await textAppears(page, '.accounts-table', '已停用')
    assert.equal(await page.$$eval('tr[data-account-id]', rows => rows.length), 1)
    const restored = await editAccount(page, viewer.accountId, { role: 'viewer', enabled: true, reason: '验收恢复观察员' })
    assert.equal(restored.role, 'viewer')
    assert.equal(restored.enabled, true)
    await textAppears(page, '.accounts-table', '暂无符合条件')
    await login(oldPage, webUrl, 'viewer')
    await textAppears(oldPage, '#role-label', '观察员')
  } finally {
    await other.close()
  }
  const history = await page.evaluate(async accountId => {
    const response = await fetch('/api/v1/admin/audit?' + new URLSearchParams({
      action: 'account.change', objectType: 'account', objectId: accountId, limit: '20',
    }))
    return (await response.json()).items
  }, viewer.accountId)
  assert.equal(history.length, 3)
  assert.deepEqual(history.map(row => row.reason).sort(), ['验收新增运营职责','验收暂停值班','验收恢复观察员'].sort())
  return { pages: [firstPage.length, secondPage.length], rolePermissions: permissionCount,
    selfAndOnlySuperProtected: protection.status, invalidatedSession: 401, disabledLogin: 401,
    roleChangedLogin: 'ops', restoredLogin: 'viewer', auditRows: history.length }
}
