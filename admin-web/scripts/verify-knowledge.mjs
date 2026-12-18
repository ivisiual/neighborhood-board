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
    await textAppears(page, '#ops-nav a[href$="/knowledge"]', '社区规则')
    await page.click('#ops-nav a[href$="/knowledge"]')
    await textAppears(page, 'main h1', '社区规则')
    await textAppears(page, 'main', '已发布且当前对住户可见')
    await textAppears(page, '.studio-link', '独立演示库')
    assert.ok(await page.$('.studio-link a[href="http://127.0.0.1:8020/"][target="_blank"][rel~=noreferrer]'))
    await page.select('main .op-filters select', 'published')
    await button(page, '查询')
    const title = marker + ' 取餐与公共交接'
    const text = '请在北门公共交接点取餐，不要上门。'
    const newText = '请在南门公共交接点取餐，不要上门。'
    const trial = dialog + ' .draft-trial'
    const question = trial + ' input'
    async function trialHit(expected) {
      const r = await statusAfter(page, 'POST', base + '/test', 200, () => button(page, '试问草稿', trial))
      assert.deepEqual(JSON.parse(r.request().postData()), {
        title, sections: [{ section: '取餐地点', text: expected }], query: '怎么取餐',
      })
      const data = await r.json()
      assert.equal(data.vectorEnabled, process.env.AGENT_TEST_VECTORS === '1')
      assert.equal(Number.isFinite(data.hits[0].vector), data.vectorEnabled)
      assert.equal(data.hits[0].quote, expected)
      await textAppears(page, trial + ' article', expected)
      await textAppears(page, trial, '检索得分')
      await textAppears(page, trial, '词项匹配')
      if (data.vectorEnabled) await textAppears(page, trial, '向量相似度')
    }
    await button(page, '新增规则')
    async function upload(name, content, status = 200) {
      const response = await statusAfter(page, 'POST', base + '/preview', status, () =>
        page.$eval(dialog + ' input[type=file]', (input, filename, body) => {
          const files = new DataTransfer()
          files.items.add(new File([body], filename, { type: 'text/markdown' }))
          input.files = files.files
          input.dispatchEvent(new Event('change', { bubbles: true }))
        }, name, content))
      return response.json()
    }
    const contents = '# 取餐地点\n' + text
    await upload('空白.md', '# 标题', 422)
    const parsed = await upload(title + '.md', contents)
    assert.equal(parsed.title, title)
    assert.deepEqual(parsed.chunks, [{ section: '取餐地点', text }])
    assert.equal(parsed.duplicateTitle ?? null, null)
    await textAppears(page, dialog, '预览切片')
    await page.click(dialog + ' summary')
    await page.type(dialog + ' [type=search]', '无匹配内容')
    await textAppears(page, dialog, '没有匹配的切片')
    await page.type(dialog + ' [name=title]', '手工内容')
    await button(page, '填入草稿', dialog)
    assert.equal(await page.$eval(dialog + ' [name=title]', el => el.value), '手工内容')
    await button(page, '确认覆盖', dialog)
    assert.equal(await page.$eval(dialog + ' [name=title]', el => el.value), title)
    assert.equal(await page.$eval(dialog + ' [name=text]', el => el.value), text)
    await page.type(question, '怎么取餐')
    await trialHit(text)
    await shot(page, 'knowledge-draft-test.png')
    // Hold the old hit until a newer question has already failed. It must not replace that error.
    const release = await page.evaluateHandle(path => {
      const original = window.fetch
      let resume, called = false
      const gate = new Promise(resolve => { resume = resolve })
      window.fetch = async (...args) => {
        if (args[0] !== path) return original(...args)
        if (called) throw new TypeError('测试夹具模拟网络异常')
        called = true
        const response = await original(...args)
        await gate
        return response
      }
      return () => { window.fetch = original; resume() }
    }, base + '/test')
    try {
      await statusAfter(page, 'POST', base + '/test', 200, () => button(page, '试问草稿', trial))
      await page.$eval(question, field => {
        field.value = '天文望远镜'
        field.dispatchEvent(new Event('input', { bubbles: true }))
      })
      await button(page, '试问草稿', trial)
      await textAppears(page, trial + ' [role=alert]', '暂时无法检索')
    } finally {
      await release.evaluate(fn => fn())
      await release.dispose()
    }
    await page.evaluate(() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve))))
    assert.equal(await page.$(trial + ' article'), null)
    assert.ok(await page.$(trial + ' [role=alert]'))
    await page.focus(question)
    const empty = await statusAfter(page, 'POST', base + '/test', 200, () => page.keyboard.press('Enter'))
    assert.equal((await empty.json()).hits.length, 0)
    await textAppears(page, trial, '未找到相关切片')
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
    async function assertNoSync() {
      const labels = await page.$$eval(row + ' button', nodes => nodes.map(n => n.textContent.trim()))
      assert.ok(labels.length && !labels.includes('重新同步'))
    }
    await textAppears(page, row, '待发布')
    await assertNoSync()
    assert.equal(await page.$eval('main .op-filters select', el => el.value), '')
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
    assert.ok(!(await ask()).citations.some(c => c.docId === id))
    await button(page, '新增规则')
    const duplicate = await upload('改名.md', contents)
    assert.equal(duplicate.duplicateTitle, title)
    await textAppears(page, dialog, '内容与《' + title + '》重复')
    await button(page, '关闭', dialog)
    const first = await action('发布', '确认发布', 'publish')
    assert.equal(first.indexStatus, 'ready')
    assert.equal(first.publishedVersion, 1)
    await assertCited(1, '北门')

    await button(page, '编辑', row)
    const editor = dialog + ' textarea[name=text]'
    await page.waitForSelector(editor)
    assert.equal(await page.$eval(question, field => field.value), '')
    await page.type(question, '怎么取餐')
    await trialHit(text)
    await page.$eval(editor, (field, value) => {
      field.value = value
      field.dispatchEvent(new Event('input', { bubbles: true }))
    }, newText)
    assert.equal(await page.$(trial + ' article'), null)
    await trialHit(newText)
    await assertCited(1, '北门')
    const edited = await statusAfter(page, 'PATCH', path, 200, () => button(page, '保存草稿', dialog))
    const saved = await edited.json()
    assert.equal(saved.publishedVersion, 1)
    assert.equal(saved.indexStatus, 'draft')
    await textAppears(page, row, '待发布')
    await assertNoSync()

    // Only this isolated dev request receives Java's built-in transient index fault.
    await page.setExtraHTTPHeaders({ 'X-Knowledge-Index': 'fail' })
    let failed
    try { failed = await action('发布', '确认发布', 'publish') }
    finally { await page.setExtraHTTPHeaders({}) }
    assert.equal(failed.indexStatus, 'failed')
    assert.equal(failed.publishedVersion, 1)
    await textAppears(page, row, '索引失败')
    await assertNoSync()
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
    await page.goto(webUrl + '/admin/rules')
    await textAppears(page, row, 'v2')
    await button(page, '重新同步', row)
    await textAppears(page, dialog, '已发布的 v2')
    await textAppears(page, dialog, '不会生成新版本')
    const sync = await statusAfter(page, 'POST', path + '/retry', 202, () => button(page, '确认同步', dialog))
    assert.deepEqual(JSON.parse(sync.request().postData()), { version: second.version })
    const synced = await sync.json()
    assert.equal(synced.publishedVersion, 2)
    assert.equal(synced.indexStatus, 'ready')
    await textAppears(page, 'main [role=status]', '已重新同步 · v2')
    await assertCited(2, '南门')
    const withdrawn = await action('撤回', '确认撤回', 'withdraw', 200)
    assert.equal(withdrawn.publishedVersion, null)
    assert.equal(withdrawn.status, 'withdrawn')
    await textAppears(page, row, '已撤回')
    await assertNoSync()
    assert.equal((await residentRequest(javaUrl, original + '2', token.data.accessToken)).status, 404)
    const after = await ask()
    assert.equal(after.kind, 'fallback', JSON.stringify(after))
    assert.equal(after.citations.length, 0)
    await button(page, '新增规则')
    assert.equal((await upload('可重新导入.md', '# 取餐地点\n' + newText)).duplicateTitle ?? null, null)
    await button(page, '关闭', dialog)
    const viewer = await browser.createBrowserContext()
    try {
      const reader = await viewer.newPage()
      await login(reader, webUrl, 'viewer')
      const denied = await reader.evaluate(async url => {
        const { token } = await (await fetch('/api/v1/admin/csrf')).json()
        const body = new FormData()
        body.append('file', new File(['test'], 'test.txt'))
        const r = await fetch(url, { method: 'POST', body, headers: { 'X-CSRF-Token': token } })
        return r.status
      }, base + '/preview')
      assert.equal(denied, 403)
      const trialDenied = await reader.evaluate(async url => {
        const { token } = await (await fetch('/api/v1/admin/csrf')).json()
        const r = await fetch(url, {
          method: 'POST', headers: { 'content-type': 'application/json', 'X-CSRF-Token': token },
          body: JSON.stringify({ title: '规则', sections: [{ section: '地点', text: '北门取餐' }], query: '怎么取餐' }),
        })
        return r.status
      }, base + '/test')
      assert.equal(trialDenied, 403)
    } finally { await viewer.close() }
    const audit = await supervisor.evaluate(async id => {
      const response = await fetch('/api/v1/admin/audit?' + new URLSearchParams({ objectType: 'knowledge', objectId: id, limit: '20' }))
      return (await response.json()).items.map(row => row.action).sort()
    }, id)
    assert.deepEqual(audit, ['knowledge.create', 'knowledge.edit', 'knowledge.publish','knowledge.publish','knowledge.retry','knowledge.retry','knowledge.withdraw'])
    return { docId: id, role: 'ops', agent: 'Python + SQLite, mock text planner',
      draftRetrieval: '导入试问、修改后重测、空结果、住户隔离和只读权限通过', firstVersion: 1, keptOnFailure: 1,
      retriedVersion: 2, resyncedVersion: synced.publishedVersion, afterWithdrawal: after.kind, auditRows: audit.length }
  } finally { await context.close() }
}
