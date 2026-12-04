import assert from 'node:assert/strict'

export async function button(page, label, scope = 'body') {
  const control = await page.waitForFunction((scope, label) =>
    [...(document.querySelector(scope)?.querySelectorAll('button') ?? [])].find(node =>
      node.textContent.trim() === label && !node.disabled && node.getClientRects().length > 0), {}, scope, label)
  try { await control.asElement().click() } finally { await control.dispose() }
}
export async function textAppears(page, selector, text) {
  await page.waitForFunction((s, t) => [...document.querySelectorAll(s)].some(n => n.getClientRects().length && n.textContent.includes(t)), {}, selector, text)
}
export function statusAfter(page, method, pathname, status, click) {
  const response = page.waitForResponse(r => new URL(r.url()).pathname === pathname && r.request().method() === method)
  return Promise.all([response, click()]).then(([r]) => {
    assert.equal(r.status(), status, method + ' ' + pathname)
    return r
  })
}
export async function login(page, webUrl, account) {
  await page.goto(webUrl + '/admin/login')
  await page.waitForSelector('[data-account="demo-' + account + '"]', { visible: true })
  await page.click('[data-account="demo-' + account + '"]')
  await page.type('#password', 'demo-local-only')
  await page.click('#login')
  await page.waitForSelector('#board[data-ready=true]')
}
