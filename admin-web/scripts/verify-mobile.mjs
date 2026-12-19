import assert from 'node:assert/strict'

const sizes = [[320,568], [360,800], [375,667], [390,844], [430,932], [844,390], [768,1024]]
const viewport = (page, width, height) => page.setViewport({ width, height, isMobile: true, hasTouch: true, deviceScaleFactor: 1 })

async function checkPage(page, name, shot) {
  await page.waitForNetworkIdle({ idleTime: 150 })
  assert.equal(new URL(page.url()).pathname, '/admin/' + name)
  for (const [width, height] of sizes) {
    await viewport(page, width, height)
    const clipped = await page.evaluate(() => {
      const targets = [document.documentElement, ...document.querySelectorAll(
        '.config-list.op-table-wrap, .config-list .op-table-wrap, .op-filters, dialog[open]'
      )]
      return targets.filter(el => el.scrollWidth > el.clientWidth + 1).map(el => el.className || el.tagName)
    })
    assert.deepEqual(clipped, [], name + ' ' + width + 'px 出现页面或操作区横向滚动')
    if (width === 390) await shot(page, 'mobile-' + name + '.png')
  }
  await viewport(page, 320, 568)
}

async function pinnedColumn(page, selector) {
  await page.waitForSelector(selector + ' tbody th')
  assert.ok(await page.$eval(selector, table => {
    const box = table.parentElement
    const left = () => table.querySelector('tbody th').getBoundingClientRect().left
    const before = left()
    box.scrollLeft = box.scrollWidth
    const pinned = box.scrollLeft > 0 && Math.abs(left() - before) < 1
    box.scrollLeft = 0
    return pinned
  }), selector + ' 首列应保持可见')
}

export async function verifyMobile(page, webUrl, shot) {
  page.setDefaultTimeout(10000)
  await viewport(page, 390, 844)
  const visit = async name => {
    await page.goto(webUrl + '/admin/' + name)
    await page.waitForSelector(name === 'login' ? '#login' : '.ops-main h1')
    await checkPage(page, name, shot)
  }
  await visit('login')
  await page.tap('[data-account="demo-super"]')
  await page.type('#password', 'demo-local-only')
  await page.tap('#login')
  await page.waitForSelector('#board[data-ready=true]')
  await checkPage(page, 'board', shot)
  await page.tap('[data-range="custom"]')
  await page.waitForSelector('#custom-dates')
  assert.ok(await page.$eval('#custom-dates', el => el.scrollWidth <= el.clientWidth))
  await page.evaluate(() => window.scrollTo(0, document.body.scrollHeight))
  assert.ok(await page.$eval('#menu-toggle', el => el.getBoundingClientRect().top >= 0 && window.scrollY > 0))
  await page.tap('#menu-toggle')
  await page.tap('#ops-nav a[href$="/daily"]')
  await page.waitForSelector('#daily-table tbody tr')
  await page.waitForFunction(() => scrollY === 0 && !document.querySelector('.menu-open'))
  await checkPage(page, 'daily', shot)
  await pinnedColumn(page, '#daily-table')

  await visit('ledger')
  await pinnedColumn(page, '#order-ledger table')
  await page.tap('#order-ledger tbody a')
  await page.waitForSelector('tr[data-id] button')
  await checkPage(page, 'orders', shot)
  await page.tap('tr[data-id] button')
  await page.waitForSelector('.order-dialog[open] dl')
  assert.ok(await page.$eval('dialog[open]', el => el.scrollWidth <= el.clientWidth))

  for (const name of ['members','content','dictionaries','flags','audit','accounts']) {
    await visit(name)
    if (['members','content','audit','accounts'].includes(name)) {
      const action = '.config-list tbody button'
      await page.waitForSelector(action, { visible: true })
      await page.tap(action)
      await page.waitForSelector('dialog[open]', { visible: true })
      await page.waitForNetworkIdle({ idleTime: 100 })
      assert.ok(await page.$eval('dialog[open]', el => el.scrollWidth <= el.clientWidth), name + ' 弹窗过宽')
      await page.keyboard.press('Escape')
      await page.waitForSelector('dialog[open]', { hidden: true })
    }
  }
  await page.tap('.range-pick button:last-child')
  await pinnedColumn(page, '.matrix')

  await visit('knowledge')
  await page.tap('.page-toolbar .op-primary')
  await page.type('dialog [name=title]', ' ')
  await page.type('dialog [name=section]', '现场交接')
  await page.type('dialog [name=text]', '未提交的测试草稿')
  await page.tap('dialog button[type=submit]')
  await page.waitForFunction(() => {
    const dialog = document.querySelector('dialog[open]')
    const alert = dialog?.querySelector('[role=alert]')
    if (!alert || alert !== document.activeElement) return false
    const rect = alert.getBoundingClientRect()
    const box = dialog.getBoundingClientRect()
    return rect.top >= box.top && rect.bottom <= box.bottom && dialog.scrollWidth <= dialog.clientWidth
  })
  console.log('移动端登录、导航、12 页多尺寸、横滑定位、查单和长表单提示通过')
}
