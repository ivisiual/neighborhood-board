import assert from 'node:assert/strict'
import { randomUUID } from 'node:crypto'
import { button, login, statusAfter, textAppears } from './browser-helpers.mjs'

const base = '/api/v1/admin/knowledge'
const dialog = 'dialog[open]'

async function residentRequest(javaUrl, path, token, body) {
  const headers = { 'content-type': 'application/json' }
  if (token) headers.authorization = 'Bearer ' + token
  const response = await fetch(javaUrl + path, {
    method: body ? 'POST' : 'GET', headers, body: body ? JSON.stringify(body) : undefined,
  })
  return { status: response.status, data: await response.json() }
}

export async function verifyKnowledge({ page: supervisor, browser, javaUrl, webUrl, marker, shot }) {
  const context = await browser.createBrowserContext()
  try {
    const page = await context.newPage()
    page.setDefaultTimeout(12000)
    await login(page, webUrl, 'ops')
    await page.goto(webUrl + '/admin/knowledge')
    const title = marker + ' 取餐与公共交接'
    const text = '请在北门公共交接点取餐，不要上门。'
    const newText = '请在南门公共交接点取餐，不要上门。'
    await button(page, '新建知识')
    await page.type(dialog + ' [name=title]', title)
    await page.type(dialog + ' [name=section]', '取餐地点')
    await page.type(dialog + ' [name=text]', text)
    const created = await statusAfter(page, 'POST', base, 201, () => button(page, '保存草稿', dialog))
    const draft = await created.json()
    assert.equal(draft.publishedVersion, null)
    const id = draft.docId
    const row = 'tr[data-doc-id="' + id + '"]'
    const path = base + '/' + id

    async function action(entry, confirm, endpoint, status = 202) {
      await button(page, entry, row)
      const response = await statusAfter(page, 'POST', path + '/' + endpoint, status, () => button(page, confirm, dialog))
      await page.waitForSelector(dialog, { hidden: true })
      return response.json()
    }
    const first = await action('发布', '确认发布', 'publish')
    assert.equal(first.indexStatus, 'ready')
    assert.equal(first.publishedVersion, 1)
    const token = await residentRequest(javaUrl, '/api/v1/dev/sessions', null, { persona: 'approved' })
    assert.equal(token.status, 200)
    async function ask() {
      const reply = await residentRequest(javaUrl, '/api/v1/chat/messages', token.data.accessToken, {
        messageId: randomUUID(), text: '怎么取餐',
      })
      assert.equal(reply.status, 200, JSON.stringify(reply.data))
      return reply.data
    }
    async function assertCited(version, quote) {
      const reply = await ask()
      assert.equal(reply.kind, 'sources', JSON.stringify(reply))
      assert.ok(reply.citations.some(c => c.docId === id && c.version === version && c.quote.includes(quote)))
    }
    await assertCited(1, '北门')

    await button(page, '编辑', row)
    const editor = dialog + ' textarea[name=text]'
    await page.waitForSelector(editor)
    await page.$eval(editor, (field, value) => {
      field.value = value
      field.dispatchEvent(new Event('input', { bubbles: true }))
    }, newText)
    const edited = await statusAfter(page, 'PATCH', path, 200, () => button(page, '保存草稿', dialog))
    const saved = await edited.json()
    assert.equal(saved.publishedVersion, 1)
    assert.equal(saved.indexStatus, 'draft')

    // Only this isolated dev request receives Java's built-in transient index fault.
    await page.setExtraHTTPHeaders({ 'X-Knowledge-Index': 'fail' })
    let failed
    try { failed = await action('发布', '确认发布', 'publish') }
    finally { await page.setExtraHTTPHeaders({}) }
    assert.equal(failed.indexStatus, 'failed')
    assert.equal(failed.publishedVersion, 1)
    await textAppears(page, row, '索引失败')
    await shot(page, 'knowledge-index-retry.png')
    await assertCited(1, '北门')
    const second = await action('重试索引', '确认重试', 'retry')
    assert.equal(second.indexStatus, 'ready')
    assert.equal(second.publishedVersion, 2)
    await assertCited(2, '南门')
    const original = '/api/v1/knowledge/' + id + '/versions/'
    assert.equal((await residentRequest(javaUrl, original + '1', token.data.accessToken)).status, 404)
    assert.equal((await residentRequest(javaUrl, original + '2', token.data.accessToken)).status, 200)
    await button(page, '预览', row)
    await textAppears(page, dialog, newText)
    await shot(page, 'knowledge-preview.png')
    await button(page, '关闭', dialog)
    const withdrawn = await action('撤回', '确认撤回', 'withdraw', 200)
    assert.equal(withdrawn.publishedVersion, null)
    assert.equal(withdrawn.status, 'withdrawn')
    assert.equal((await residentRequest(javaUrl, original + '2', token.data.accessToken)).status, 404)
    const after = await ask()
    assert.equal(after.kind, 'fallback', JSON.stringify(after))
    assert.equal(after.citations.length, 0)
    const audit = await supervisor.evaluate(async id => {
      const response = await fetch('/api/v1/admin/audit?' + new URLSearchParams({ objectType: 'knowledge', objectId: id, limit: '20' }))
      return (await response.json()).items.map(row => row.action).sort()
    }, id)
    assert.deepEqual(audit, ['knowledge.create', 'knowledge.edit', 'knowledge.publish','knowledge.publish','knowledge.retry','knowledge.withdraw'])
    return { docId: id, role: 'ops', agent: 'Python + SQLite, mock text planner', firstVersion: 1, keptOnFailure: 1,
      retriedVersion: 2, afterWithdrawal: after.kind, auditRows: audit.length }
  } finally { await context.close() }
}
