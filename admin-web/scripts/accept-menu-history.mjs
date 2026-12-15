// Exercise the WeChat page, Java and the local agent against disposable databases.
import assert from 'node:assert/strict'
import { withEnvironment } from './operations-fixture.mjs'
import { startKnowledgeAgent } from './knowledge-agent.mjs'
import { mini, openPage } from './wechat-page-fixture.mjs'

const java = mini('./java-client')
const config = mini('./config')
const tap = dataset => ({ currentTarget: { dataset } })

async function exercise({ javaUrl, sql }) {
  config.javaBase = javaUrl
  config.communityCode = 'D001'
  // Give yesterday and tomorrow a dish with the same title but different prices.
  const today = sql("SELECT (now() AT TIME ZONE 'Asia/Shanghai')::date")
  sql(`
    WITH menu(key, name, delta, slot, price) AS (VALUES
      ('seed-post-1','番茄牛腩饭', 1,'lunch',1800),
      ('seed-post-2','番茄牛腩饭',-1,'lunch',2350),
      ('seed-post-5','红烧猪脚饭',-1,'dinner',1950)
    ), changed AS (
      UPDATE board.post p SET title=m.name, display_price_fen=m.price,
        service_date=date '${today}'+m.delta, slots=ARRAY[m.slot],
        cutoff_at=((date '${today}'+m.delta)+time '11:00') AT TIME ZONE 'Asia/Shanghai',
        created_at=now()-interval '2 days'
      FROM menu m WHERE p.request_key=m.key RETURNING p.*
    )
    UPDATE board.meal_offer o SET service_date=p.service_date, slots=p.slots,
      cutoff_at=p.cutoff_at, unit_price_fen=p.display_price_fen
    FROM changed p WHERE o.post_id=p.id;
  `)
  const snapshot = () => sql(`SELECT (SELECT count(*) FROM board.order_draft),
    (SELECT count(*) FROM board.meal_order), array_agg(remaining_qty ORDER BY id) FROM board.meal_offer`)
  const before = snapshot()
  global.wx = {
    getDeviceInfo: () => ({ platform: 'devtools' }),
    getAccountInfoSync: () => ({ miniProgram: { envVersion: 'develop' } }),
    showToast() {},
    async request({ method, url, header, data, success, fail }) {
      try {
        assert.equal(new URL(url).origin, javaUrl)
        const res = await fetch(url, { method, headers: header, body: JSON.stringify(data) })
        const raw = await res.text()
        success({ statusCode: res.status, header: Object.fromEntries(res.headers), data: raw ? JSON.parse(raw) : undefined })
      } catch (e) { fail({ errMsg: e.message }) }
    }
  }
  try {
    await java.loginDev()
    const chat = openPage('chat')
    await chat.onShow()
    async function ask(question, kind = 'text') {
      await chat.send(question)
      assert.ok(!chat.data.error, chat.data.error)
      const reply = chat.data.turns.at(-1)
      assert.equal(reply.kind, kind, question + ' ' + reply.text)
      if (kind === 'text') {
        assert.deepEqual(reply.offers, [])
        assert.equal(reply.draft, null)
        assert.equal(chat.data.booking, null)
      }
      return reply
    }
    const live = await ask('明天有什么饭', 'offers')
    const selection = tap({ index: chat.data.turns.length - 1, id: live.offers[0].offerId })
    chat.startBooking(selection)
    chat.stepQty(tap({ delta: 1 }))
    assert.equal(chat.data.booking.qty, 2)
    const history = await ask('昨天有什么饭')
    assert.match(history.text, /午餐.*番茄牛腩饭.*23\.50\s*元.*\n晚餐.*红烧猪脚饭.*19\.50/)
    chat.startBooking(selection)
    assert.equal(chat.data.booking, null)
    assert.match((await ask('第一份多少钱')).text, /23\.50/)
    assert.doesNotMatch((await ask('那晚餐呢')).text, /番茄/)
    assert.match((await ask('来一份')).text, /不能预订/)
    const next = await ask('明天有什么饭', 'offers')
    assert.equal(next.offers[0].unitPriceFen, 1800)
    chat.startBooking(tap({ index: chat.data.turns.length - 1, id: next.offers[0].offerId }))
    assert.equal(chat.data.booking.qty, 1)
    assert.equal(snapshot(), before)
    console.log('隔离库历史菜单通过。跨日同名菜、单价、售罄、追问、旧选择及恢复选餐正常，草稿、订单和库存均未改变。')
  } finally {
    java.reset()
    delete global.wx
    delete global.Page
  }
}

await withEnvironment(exercise, { prepareAgent: startKnowledgeAgent, clock: new Date().toISOString() })
