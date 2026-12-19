import assert from 'node:assert/strict'

const sizes = [[320,568], [360,800], [375,667], [390,844], [430,932], [600,800], [601,800], [844,390], [768,1024], [1366,900]]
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
    if (name === 'orders' || name === 'members') {
      const state = await page.evaluate(() => {
        const visible = selector => Boolean(document.querySelector(selector)?.offsetWidth)
        const row = document.querySelector('tbody tr')
        return [visible('.quick-nav a'), visible('.op-filters'), getComputedStyle(row).display, row.getBoundingClientRect().top]
      })
      if (width <= 600) {
        assert.deepEqual(state.slice(0,3), [true, false, 'grid'])
        assert.ok(state[3] >= 56 && state[3] < 200, '首条记录应在筛选栏下方并进入首屏')
      } else if (width > 960) {
        assert.deepEqual(state.slice(0,3), [false, true, 'table-row'])
      }
    }
    if (width === 390) await shot(page, 'mobile-' + name + '.png')
  }
  await viewport(page, 320, 568)
}

async function tapInView(page, selector) {
  await page.$eval(selector, el => el.scrollIntoView({ block: 'center' }))
  await page.tap(selector)
}

async function switchMetrics(page, root) {
  for (const side of ['last','first']) {
    const selector = root + ' .metric-groups button:' + side + '-child'
    await tapInView(page, selector)
    await page.waitForFunction((root, selector, side) => {
      const box = document.querySelector(root + ' .metric-scroller .dash-table-scroll')
      const end = side === 'last' ? box.scrollWidth - box.clientWidth : 0
      return Math.abs(box.scrollLeft - end) < 2 && document.querySelector(selector).getAttribute('aria-pressed') === 'true'
    }, {}, root, selector, side)
  }
}

async function verifyOrderFilters(page, shot) {
  const day = new URL(page.url()).searchParams.get('day')
  assert.ok(day)
  const summary = () => page.$eval('.filter-toggle', el => el.innerText)
  assert.ok((await summary()).includes(day) && (await summary()).includes('手动下单'))
  for (const width of [320, 390]) {
    await viewport(page, width, width === 320 ? 568 : 844)
    await page.tap('.filter-toggle')
    await page.waitForSelector('.op-filters', { visible: true })
    assert.ok(await page.$eval('.op-filters', el => el.scrollWidth <= el.clientWidth))
    if (width === 320) {
      assert.deepEqual(await page.$$eval('.op-filters input[type=date]', fields => fields.map(el => el.value)), [day, day])
      await page.$eval('.op-filters input[type=date]', el => {
        el.value = ''
        el.dispatchEvent(new Event('input', { bubbles: true }))
      })
      await tapInView(page, '.op-filters [type=submit]')
      await page.waitForSelector('.op-error', { visible: true })
      assert.equal(await page.$eval('.filter-toggle', el => el.getAttribute('aria-expanded')), 'true')
      await tapInView(page, '.op-filters .phone-reset')
      await page.waitForSelector('.filter-toggle[aria-expanded=false]')
      assert.match(await summary(), /全部订单/)
    } else {
      await page.select('#order-status', 'COMPLETED')
      await shot(page, 'mobile-filter.png')
      await tapInView(page, '.op-filters [type=submit]')
      await page.waitForSelector('.filter-toggle[aria-expanded=false]')
      assert.match(await summary(), /已交接/)
    }
    await page.waitForSelector('tr[data-id] button')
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
  await tapInView(page, '#board .dash-split .dash-column:last-child button')
  await page.waitForSelector('.trend-detail', { visible: true })
  assert.match(await page.$eval('.trend-detail', el => el.innerText), /2 单/)
  await tapInView(page, '.pending-link')
  await page.waitForSelector('.members-table [data-state=pending]')
  await page.tap('.quick-nav a[href$="/board"]')
  await page.waitForSelector('#board[data-ready=true]')
  await page.tap('[data-range="custom"]')
  await page.waitForSelector('#custom-dates')
  assert.ok(await page.$eval('#custom-dates', el => el.scrollWidth <= el.clientWidth))
  await page.evaluate(() => window.scrollTo(0, document.body.scrollHeight))
  assert.ok(await page.$eval('#menu-toggle', el => el.getBoundingClientRect().top >= 0 && window.scrollY > 0))
  await page.tap('#menu-toggle')
  await page.waitForSelector('#ops-sidebar', { visible: true })
  await page.waitForSelector('#ops-nav a:focus')
  await page.keyboard.press('Escape')
  await page.waitForSelector('#menu-toggle:focus')
  await page.tap('#menu-toggle')
  await page.waitForSelector('#ops-nav a:focus')
  assert.ok(await page.$eval('#ops-nav a[href$="/audit"]', el =>
    el.getBoundingClientRect().bottom <= document.querySelector('.quick-nav').getBoundingClientRect().top))
  await shot(page, 'mobile-menu.png')
  await page.tap('#ops-nav a[href$="/daily"]')
  await page.waitForSelector('#daily-table tbody tr')
  await page.waitForFunction(() => scrollY === 0 && !document.querySelector('.menu-open'))
  await checkPage(page, 'daily', shot)
  await pinnedColumn(page, '#daily-table')
  await switchMetrics(page, '#daily')

  await page.tap('.quick-nav a[href$="/ledger"]')
  await page.waitForSelector('#order-ledger tbody a')
  await checkPage(page, 'ledger', shot)
  await pinnedColumn(page, '#order-ledger table')
  await switchMetrics(page, '#order-ledger')
  await page.select('[name=orderSource]', 'manual')
  await page.waitForSelector('#order-ledger[data-order-source=manual] tbody a')
  await tapInView(page, '#order-ledger tbody a')
  await page.waitForSelector('tr[data-id] button')
  await checkPage(page, 'orders', shot)
  await verifyOrderFilters(page, shot)
  await page.tap('tr[data-id] button')
  await page.waitForSelector('.order-dialog[open] dl')
  assert.ok(await page.$eval('dialog[open]', el => el.scrollWidth <= el.clientWidth))

  for (const name of ['members','content','dictionaries','flags','audit','accounts']) {
    await visit(name)
    if (name !== 'flags') {
      await tapInView(page, '.filter-toggle')
      await page.waitForSelector('.op-filters', { visible: true })
      assert.ok(await page.$eval('.op-filters', el => el.scrollWidth <= el.clientWidth + 1), name + ' 展开的筛选区过宽')
      await tapInView(page, '.filter-toggle')
      await page.waitForSelector('.op-filters', { hidden: true })
    }
    const action = name === 'flags' ? '.flags-list button' : '.config-list tbody button'
    await page.waitForSelector(action, { visible: true })
    await tapInView(page, action)
    await page.waitForSelector('dialog[open]', { visible: true })
    await page.waitForNetworkIdle({ idleTime: 100 })
    assert.ok(await page.$eval('dialog[open]', el => el.scrollWidth <= el.clientWidth), name + ' 弹窗过宽')
    await page.keyboard.press('Escape')
    await page.waitForSelector('dialog[open]', { hidden: true })
    if (name === 'content') {
      await tapInView(page, '.filter-toggle')
      await page.type('.op-filters input[type=search]', 'draft-only')
      await tapInView(page, '.filter-toggle')
      await tapInView(page, '.range-pick button:last-child')
      await tapInView(page, '.range-pick button:first-child')
      await page.waitForNetworkIdle({ idleTime: 100 })
      assert.equal(await page.$eval('.op-filters input[type=search]', el => el.value), '')
      assert.ok(await page.$('.content-table .content-subject'))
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
