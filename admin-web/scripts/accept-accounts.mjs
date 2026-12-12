// Native WeChat page logic, real HTTP. All credentials and password changes live in this isolated run.
import assert from 'node:assert/strict'
import { randomBytes } from 'node:crypto'
import { withEnvironment } from './operations-fixture.mjs'
import { mini, openPage } from './wechat-page-fixture.mjs'

const java = mini('./java-client')
const config = mini('./config')
const initial = randomBytes(12).toString('hex')
const changed = randomBytes(12).toString('hex')
const form = value => ({ detail: { value } })

async function acceptance({ javaUrl }) {
  config.javaBase = javaUrl
  config.communityCode = 'D001'
  const calls = []
  let route = ''
  let bearer
  global.wx = {
    getDeviceInfo: () => ({ platform: 'devtools' }),
    getAccountInfoSync: () => ({ miniProgram: { envVersion: 'develop' } }),
    reLaunch({ url, complete }) { route = url; complete?.() },
    async request({ url, method, header, data, success, fail }) {
      const { origin, pathname } = new URL(url)
      assert.equal(origin, javaUrl)
      calls.push(pathname)
      try {
        const result = await fetch(url, { method, headers: header, body: JSON.stringify(data) })
        const body = result.status === 204 ? '' : await result.json()
        if (body.accessToken) bearer = 'Bearer ' + body.accessToken
        success({ statusCode: result.status, data: body, header: Object.fromEntries(result.headers) })
      } catch (error) { fail({ errMsg: error.message }) }
    },
  }
  async function status(credential) {
    const res = await fetch(javaUrl + '/api/v1/me', { headers: { Authorization: credential } })
    return res.status
  }
  async function login(index, password, expected) {
    const phone = '1390000100' + index
    const page = openPage('login', { source: 'invite' })
    const count = calls.length
    route = ''
    await page.onShow()
    assert.equal(calls.length, count, '进入登录页时不得自动登录')
    page.choose({ currentTarget: { dataset: { method: 'phone' } } })
    await page.phone(form({ phone, password }))
    assert.equal(page.data.error, '')
    assert.equal(route, '/pages/' + (expected === 'approved' ? 'board' : 'resident') + '/index?source=invite')
    const account = openPage('account')
    await account.onShow()
    assert.equal(account.data.status, expected)
    assert.ok(account.data.canChange && account.data.maskedPhone.endsWith(phone.slice(-4)))
    for (const view of [page, account]) {
      const rendered = JSON.stringify(view.data)
      assert.ok(!rendered.includes(password) && !rendered.includes(phone), '页面状态不保留明文凭据')
    }
    return account
  }
  async function leave(page) {
    const session = bearer
    await page.logout()
    assert.match(route, /^\/pages\/login\/index/)
    assert.equal(await status(session), 401)
    assert.equal(java.isLoggedIn(), false)
    assert.ok(!page.data.nickname && !page.data.maskedPhone)
  }
  try {
    const people = new Set()
    for (const [index, expected] of [[1,'approved'],[2,'approved'],[3,'pending'],[4,'revoked']]) {
      const account = await login(index, initial, expected)
      people.add((await java.getMe()).memberId)
      if (expected === 'approved') await java.listOrders()
      else await assert.rejects(java.listOrders(), error => error.status === 403)
      await leave(account)
    }
    assert.equal(people.size, 4)
    await login(1, initial, 'approved')
    const firstSession = bearer
    java.reset() // second client, original session still valid
    const page = await login(1, initial, 'approved')
    const secondSession = bearer
    assert.equal(await status(firstSession), 200)
    page.toggle()
    await page.change(form({ currentPassword: initial, newPassword: changed, confirmPassword: changed }))
    assert.equal(page.data.error, '')
    assert.equal(java.isLoggedIn(), false)
    assert.equal(await status(firstSession), 401)
    assert.equal(await status(secondSession), 401)
    await leave(await login(1, changed, 'approved'))
    assert.ok(!calls.some(path => path.endsWith('/dev/sessions') || path.endsWith('/auth/wechat')))
    console.log('四种住户身份、邀请入口、退出、修改密码、旧会话撤销及重新登录通过')
  } finally {
    java.reset()
    delete global.wx
    delete global.Page
  }
}

await withEnvironment(acceptance, {
  backendEnv: { APP_PHONE_DEMO_ENABLED: 'true', APP_PHONE_DEMO_PASSWORD: initial },
})
