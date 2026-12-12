import assert from 'node:assert/strict'
import { randomUUID } from 'node:crypto'
import { button, statusAfter, textAppears } from './browser-helpers.mjs'

const flags = '/api/v1/admin/feature-flags'
const dictionaries = '/api/v1/admin/dictionaries/'
const offer = '00000000-0000-4000-8000-000000000301'
const dialog = 'dialog[open]'

async function adminGet(page, path) {
  const reply = await page.evaluate(async path => {
    const response = await fetch(path)
    return { status: response.status, body: await response.json() }
  }, path)
  assert.equal(reply.status, 200, path)
  return reply.body
}

async function resident(javaUrl) {
  const response = await fetch(javaUrl + '/api/v1/dev/sessions', {
    method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ persona: 'approved' }),
  })
  assert.ok(response.ok)
  const { accessToken } = await response.json()
  return async function request(method, path, body, status) {
    const response = await fetch(javaUrl + '/api/v1' + path, {
      method, headers: { 'Content-Type': 'application/json', Authorization: 'Bearer ' + accessToken, 'Idempotency-Key': randomUUID() },
      body: body === undefined ? undefined : JSON.stringify(body),
    })
    const result = await response.json()
    assert.equal(response.status, status, method + ' ' + path + ' · ' + (result.code ?? ''))
    if (status === 403) assert.equal(result.code, 'FEATURE_DISABLED')
    return result
  }
}

export async function toggleFlag(page, code, enabled, reason) {
  const row = '[data-flag="' + code + '"]'
  await button(page, enabled ? '启用' : '停用', row)
  await page.type(dialog + ' [name=reason]', reason)
  await statusAfter(page, 'PATCH', flags + '/' + code, 200, () => button(page, enabled ? '确认启用' : '确认停用', dialog))
  await textAppears(page, row, enabled ? '已启用' : '已停用')
}

export async function createItem(page, kind, code, label) {
  const selector = '[data-kind="' + kind + '"]'
  await page.waitForSelector(selector, { visible: true })
  await page.click(selector)
  await button(page, kind === 'pickup' ? '新增取餐点' : '新增处置原因')
  await page.type(dialog + ' input[name=code]', code)
  await page.type(dialog + ' input[name=label]', label)
  await page.type(dialog + ' [name=reason]', '为本轮联调新增选项')
  const response = await statusAfter(page, 'POST', dictionaries + kind + '/items', 201, () => button(page, '保存', dialog))
  await textAppears(page, '[data-code="' + code + '"]', label)
  return response.json()
}

async function changeItem(page, kind, item, change, value) {
  const row = '[data-code="' + item.code + '"]'
  await button(page, change === 'enabled' ? (value ? '启用' : '停用') : '编辑', row)
  let confirmation = value ? '确认启用' : '确认停用'
  if (change === 'label') {
    assert.ok(await page.$eval(dialog + ' input[name=code]', e => e.readOnly), '业务编码保持不可编辑')
    await page.$eval(dialog + ' input[name=label]', e => {
      e.value = ''
      e.dispatchEvent(new Event('input', { bubbles: true }))
    })
    await page.type(dialog + ' input[name=label]', value)
    confirmation = '保存'
  } else if (change === 'sortOrder') {
    await page.$eval(dialog + ' input[name=sortOrder]', (node, order) => {
      node.value = String(order)
      node.dispatchEvent(new Event('input', { bubbles: true }))
    }, value)
    confirmation = '保存'
  }
  await page.type(dialog + ' [name=reason]', '本轮调整 ' + item.code)
  await statusAfter(page, 'PATCH', dictionaries + kind + '/items/' + item.id, 200, () => button(page, confirmation, dialog))
  await textAppears(page, row, change === 'enabled' ? (value ? '已启用' : '已停用') : String(value))
}

// Drop only the first response after Java has processed the submission.
async function recoveryCases(page, webUrl, sql) {
  await page.goto(webUrl + '/admin/flags')
  const row = '[data-flag="booking"]'
  await button(page, '停用', row)
  await page.type(dialog + ' [name=reason]', '并发开关验证')
  sql("UPDATE board.feature_flag SET version=version+1 WHERE code='booking' AND community_id='00000000-0000-4000-8000-000000000001';")
  await statusAfter(page, 'PATCH', flags + '/booking', 409, () => button(page, '确认停用', dialog))
  await page.waitForSelector(dialog, { hidden: true })
  await textAppears(page, row, '已启用')
  await textAppears(page, '[role=status]', '核对最新状态')

  await page.goto(webUrl + '/admin/dictionaries')
  const target = dictionaries + 'reason/items'
  await button(page, '新增处置原因')
  const input = name => dialog + ' input[name="' + name + '"]'
  async function replace(name, value) {
    await page.$eval(input(name), node => { node.value = ''; node.dispatchEvent(new Event('input', {bubbles: true})) })
    await page.type(input(name), value)
  }
  await replace('code', 'bad')
  assert.equal(await page.$eval(input('code'), node => node.validity.patternMismatch), true)
  await replace('code', 'PRIVATE_INFO')
  await replace('label', '并发重试验收')
  await replace('sortOrder', '-1')
  assert.equal(await page.$eval(input('sortOrder'), node => node.validity.rangeUnderflow), true)
  await replace('sortOrder', '1')
  await page.type(dialog + ' [name=reason]', '核对重试后审计记录')
  const rejected = await statusAfter(page, 'POST', target, 422, () => button(page, '保存', dialog))
  const initialKey = rejected.request().headers()['idempotency-key']
  await page.waitForSelector(dialog + ' [role=alert]')
  assert.equal(await page.$eval(input('label'), node => node.value), '并发重试验收')
  await replace('code', 'V03_RETRY')
  const restore = await page.evaluateHandle(path => {
    const original = window.fetch
    let dropped = false
    window.fetch = async (...args) => {
      const response = await original(...args)
      if (!dropped && response.ok && new URL(response.url).pathname === path && args[1]?.method === 'POST') {
        dropped = true
        await response.text()
        throw new TypeError('测试夹具丢失回包')
      }
      return response
    }
    return () => { window.fetch = original }
  }, target)
  try {
    const first = await statusAfter(page, 'POST', target, 201, () => button(page, '保存', dialog))
    await textAppears(page, dialog + ' [role=alert]', '尚未确认')
    assert.equal(await page.$eval(input('code'), node => node.matches(':disabled')), true)
    const retry = await statusAfter(page, 'POST', target, 201, () => button(page, '重试原请求', dialog))
    const firstKey = first.request().headers()['idempotency-key']
    assert.ok(firstKey)
    assert.notEqual(firstKey, initialKey, '编辑参数后应使用新确认键')
    assert.equal(retry.request().headers()['idempotency-key'], firstKey)
    assert.equal(retry.request().postData(), first.request().postData())
    const item = await retry.json()
    assert.equal((await adminGet(page, '/api/v1/admin/audit?action=dict.create&objectId=' + item.id)).items.length, 1)
    await textAppears(page, '[data-code="V03_RETRY"]', '并发重试验收')
  } finally {
    await page.evaluate(fn => fn(), restore)
    await restore.dispose()
  }
}

export async function verifyConfig({ page, webUrl, javaUrl, sql, marker, shot }) {
  await recoveryCases(page, webUrl, sql)
  const call = await resident(javaUrl)
  const postId = sql(`SELECT id FROM board.post WHERE title='${marker}';`)
  const comments = '/posts/' + postId + '/comments'
  const makeComment = (body, status) => call('POST', comments, { body, visibility: 'public' }, status)
  const draft = () => ({ offerId: offer, slot: 'dinner', qty: 1 })
  const ordered = await call('POST', '/order-drafts', draft(), 200)
  const order = await call('POST', '/order-drafts/' + ordered.draftId + '/confirm', undefined, 200)
  const pending = await call('POST', '/order-drafts', draft(), 200)

  await page.goto(webUrl + '/admin/flags')
  await toggleFlag(page, 'booking', false, '核对餐食暂停')
  await call('POST', '/order-drafts', draft(), 403)
  await call('POST', '/order-drafts/' + pending.draftId + '/confirm', undefined, 403)
  assert.equal((await call('GET', '/orders/' + order.orderId, undefined, 200)).status, 'SUBMITTED')
  await page.goto(webUrl + '/admin/orders')
  await button(page, '确认交接', '[data-id="' + order.orderId + '"]')
  await statusAfter(page, 'POST', '/api/v1/admin/orders/' + order.orderId + '/complete', 200, () => button(page, '确认完成交接', '#order-confirm'))
  assert.equal((await call('GET', '/orders/' + order.orderId, undefined, 200)).status, 'COMPLETED')
  await page.goto(webUrl + '/admin/flags')
  await toggleFlag(page, 'booking', true, '恢复餐食预订')
  await call('POST', '/order-drafts', draft(), 200)

  await toggleFlag(page, 'assistant', false, '核对暂停提问')
  await call('POST', '/chat/messages', { messageId: randomUUID(), text: '怎么取餐' }, 403)
  await call('POST', '/order-drafts', draft(), 200)
  await toggleFlag(page, 'assistant', true, '恢复客服')

  const firstComment = await makeComment('开关验收留言', 201)
  await toggleFlag(page, 'comments', false, '核对暂停留言')
  await makeComment('此条应被阻止', 403)
  const existing = await call('GET', comments, undefined, 200)
  assert.ok(existing.items.some(item => item.commentId === firstComment.commentId), '停用后保留已有留言')
  await toggleFlag(page, 'comments', true, '恢复发表留言')
  const secondComment = await makeComment('字典原因验收', 201)
  await page.click('.entry-preview summary')
  await shot(page, 'flags.png')
  const auditRows = (await adminGet(page, '/api/v1/admin/audit?action=flag.update&limit=100')).items
  for (const code of ['booking', 'assistant', 'comments']) {
    const affected = auditRows.filter(row => row.objectId === code)
    assert.ok(affected.some(row => row.beforeSummary.enabled && !row.afterSummary.enabled && row.reason))
    assert.ok(affected.some(row => !row.beforeSummary.enabled && row.afterSummary.enabled && row.reason))
  }

  await page.goto(webUrl + '/admin/dictionaries')
  const reason = await createItem(page, 'reason', 'V03_REASON', '验收原因原标签')
  await button(page, '新表单预览')
  await textAppears(page, '[aria-label="新表单可用选项"]', reason.label)
  await page.goto(webUrl + '/admin/content')
  await button(page, '留言', '[aria-label="内容类型"]')
  await button(page, '隐藏', '[data-row-id="' + secondComment.commentId + '"]')
  await page.waitForSelector(dialog + ' select option[value="V03_REASON"]')
  await page.select(dialog + ' select', reason.code)
  await statusAfter(page,'POST','/api/v1/admin/comments/' + secondComment.commentId + '/hide',200,() => button(page,'确认隐藏留言',dialog))
  await page.goto(webUrl + '/admin/dictionaries')
  await changeItem(page, 'reason', reason, 'label', '已调整的处置原因')
  await changeItem(page, 'reason', reason, 'enabled', false)
  assert.ok(!(await adminGet(page, '/api/v1/admin/form-options/reason?limit=100')).items.some(row => row.code === reason.code))
  const audit = await adminGet(page, '/api/v1/admin/audit?action=comment.hide&objectId=' + secondComment.commentId)
  assert.equal(audit.items[0].afterSummary.reasonLabel, reason.label)

  await page.click('[data-kind="pickup"]')
  await textAppears(page, '.dict-head', '新增取餐点')
  await page.type('main .op-filters input[type=search]', 'V03_NO_SUCH_PICKUP')
  await button(page, '查询')
  await textAppears(page, 'main [role=status]', '没有符合条件的公共取餐点')
  await button(page, '清除筛选')
  const pickup = await createItem(page, 'pickup', 'V03_PICKUP', '验收公共取餐点')
  const pickupPath = '/form-options/pickup?limit=100'
  assert.ok((await call('GET', pickupPath, undefined, 200)).items.some(row => row.code === pickup.code && row.label === pickup.label))
  await changeItem(page, 'pickup', pickup, 'label', '新取餐点名称')
  assert.ok((await call('GET', pickupPath, undefined, 200)).items.some(row => row.code === pickup.code && row.label === '新取餐点名称'))
  await changeItem(page, 'pickup', pickup, 'enabled', false)
  assert.ok(!(await call('GET', pickupPath, undefined, 200)).items.some(row => row.code === pickup.code))
  await changeItem(page, 'pickup', pickup, 'sortOrder', 17)
  await changeItem(page, 'pickup', pickup, 'enabled', true)
  const restored = (await call('GET', pickupPath, undefined, 200)).items.find(row => row.code === pickup.code)
  assert.equal(restored?.label, '新取餐点名称')
  assert.equal(restored.sortOrder, 17)
  const changes = (await adminGet(page, '/api/v1/admin/audit?action=dict.update&objectId=' + pickup.id)).items
  assert.ok(changes.some(event => event.reason === '本轮调整 ' + pickup.code &&
    event.beforeSummary.sortOrder === 0 && event.afterSummary.sortOrder === 17 &&
    event.afterSummary.type === 'pickup' && event.afterSummary.code === pickup.code))
  await button(page, '新表单预览')
  await page.waitForSelector('[aria-label="新表单可用选项"] ul')
  await shot(page, 'dictionaries.png')
  return { flags: ['booking','assistant','comments'], creationBlocked: ['draft','confirm','chat','comment'],
    recovery: '版本过期重读，422 后保留输入并换键，丢失成功回包后同键同体且仅一笔审计', pastOrder: 'COMPLETED', pastCommentReadable: true, switchesRestored: true,
    reasonSnapshot: audit.items[0].afterSummary.reasonLabel, pickupPublicOptions: '新增、改名、停用、排序、重新启用和审计均已核对' }
}
