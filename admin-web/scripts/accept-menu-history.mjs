// Exercise the WeChat page, Java and the local agent against disposable databases.
import assert from 'node:assert/strict'
import { randomBytes } from 'node:crypto'
import { withEnvironment } from './operations-fixture.mjs'
import { startKnowledgeAgent } from './knowledge-agent.mjs'
import { mini, openPage } from './wechat-page-fixture.mjs'

const java = mini('./java-client')
const config = mini('./config')
const tap = dataset => ({ currentTarget: { dataset } })
const password = randomBytes(12).toString('hex')

async function verifyPreferences(chat, ask, streams, dropNextResponse) {
  let dialog
  wx.showModal = options => { dialog = options }
  const switchAccount = async phone => {
    chat.onHide()
    await java.logout()
    await java.loginPhone(phone, password)
    await chat.onShow()
    assert.equal(chat.data.canChat, true)
    assert.deepEqual(chat.data.turns, [])
    assert.equal(chat.data.preferenceEditor, null)
  }
  const checkSelection = async expected => {
    await chat.openPreferences()
    if (streams.at(-1)?.error) throw streams.at(-1).error
    assert.equal(chat.data.preferenceEditor?.selection, expected, chat.data.error || chat.data.turns.at(-1)?.text)
  }
  const toggle = label => chat.togglePreference(tap({ label }))
  const start = streams.length
  await switchAccount('13900001002')
  assert.match((await ask('我不吃香菜，平时喜欢清淡一点。')).text, /还没有保存/)
  await checkSelection('')
  toggle('不吃香菜')
  toggle('偏好清淡')
  await chat.savePreferences()
  assert.match(chat.data.turns.at(-1).text, /^偏好已改为：不吃香菜、偏好清淡/)
  const previous = chat.session.conversationId
  chat.newConversation()
  dialog.success({ confirm: true })
  assert.deepEqual(chat.data.turns, [])
  const menu = await ask('今天有什么好吃的？', 'offers')
  assert.notEqual(menu.conversationId, previous)
  assert.match(menu.text, /不吃香菜、偏好清淡/)
  assert.deepEqual(menu.offers.map(row => row.title), ['清炒时蔬饭'])
  await checkSelection('不吃香菜、偏好清淡')
  toggle('不吃香菜')
  toggle('不吃辣')
  dropNextResponse()
  await chat.savePreferences()
  assert.equal(chat.data.canRetry, true)
  assert.equal(chat.data.preferenceEditor, null)
  await chat.retry()
  if (streams.at(-1)?.error) throw streams.at(-1).error
  assert.equal(streams.at(-1).id, streams.at(-2).id)
  assert.match(chat.data.turns.at(-1).text, /^偏好已改为：偏好清淡、不吃辣|偏好没有再次更改/)
  await switchAccount('13900001001')
  await checkSelection('')
  const otherMenu = await ask('今天有什么好吃的？', 'offers')
  assert.deepEqual(otherMenu.offers.map(row => row.title).sort(), ['清炒时蔬饭', '香菜拌豆干'].sort())
  await switchAccount('13900001002')
  await checkSelection('偏好清淡、不吃辣')
  chat.clearPreferences()
  assert.equal(dialog.confirmText, '清空')
  await dialog.success({ confirm: true })
  assert.match(chat.data.turns.at(-1).text, /已清空/)
  await checkSelection('')
  assert.equal(streams.length - start, 12)
}

async function exercise({ javaUrl, sql }, compareOnly = false) {
  config.javaBase = javaUrl
  config.communityCode = 'D001'
  // Give yesterday and tomorrow a dish with the same title but different prices.
  const today = sql("SELECT (now() AT TIME ZONE 'Asia/Shanghai')::date")
  sql(`
    WITH menu(key, name, delta, slot, price) AS (VALUES
      ('seed-post-1','番茄牛腩饭', 1,'lunch',1800),
      ${compareOnly ? "('seed-post-2','清淡丝瓜鸡蛋面',1,'dinner',1400)"
                     : "('seed-post-2','番茄牛腩饭',-1,'lunch',2350)"},
      ('seed-post-3','香菜拌豆干', 0,'dinner',1500),
      ('seed-post-6','清炒时蔬饭', 0,'dinner',1500),
      ('seed-post-5','红烧猪脚饭',-1,'dinner',1950)
    ), changed AS (
      UPDATE board.post p SET title=m.name, display_price_fen=m.price, state='open',
        service_date=date '${today}'+m.delta, slots=ARRAY[m.slot],
        cutoff_at=((date '${today}'+m.delta)+
          CASE WHEN m.delta=0 THEN time '23:59:59.999999' ELSE time '11:00' END) AT TIME ZONE 'Asia/Shanghai',
        created_at=now()-interval '2 days'
      FROM menu m WHERE p.request_key=m.key RETURNING p.*
    )
    UPDATE board.meal_offer o SET service_date=p.service_date, slots=p.slots, enabled=true,
      cutoff_at=p.cutoff_at, unit_price_fen=p.display_price_fen
    FROM changed p WHERE o.post_id=p.id;
  `)
  const snapshot = () => sql(`SELECT (SELECT count(*) FROM board.order_draft),
    (SELECT count(*) FROM board.meal_order), array_agg(remaining_qty ORDER BY id) FROM board.meal_offer`)
  const before = snapshot()
  const streams = []
  const painted = []
  let disconnect = false
  global.wx = {
    getDeviceInfo: () => ({ platform: 'devtools' }),
    getAccountInfoSync: () => ({ miniProgram: { envVersion: 'develop' } }),
    showToast() {},
    request(options) {
      if (!options.enableChunked) return this.plain(options)
      const { method, url, header, data, success, fail } = options
      const controller = new AbortController()
      const trace = { id: data.messageId, bytes: [] }
      streams.push(trace)
      let onChunk
      async function read() {
        assert.equal(url, javaUrl + '/api/v1/chat/messages/stream')
        const res = await fetch(url, { method, headers: header, body: JSON.stringify(data), signal: controller.signal })
        assert.equal(res.status, 200)
        assert.match(res.headers.get('content-type'), /^application\/x-ndjson/)
        for await (const bytes of res.body) {
          trace.bytes.push(bytes)
          // Lose the final frame once, after Java has already handled the request.
          if (!disconnect) onChunk({ data: Uint8Array.from(bytes).buffer })
        }
        const frames = Buffer.concat(trace.bytes).toString('utf8').trim().split('\n').map(line => JSON.parse(line))
        assert.equal(frames[0].type, 'start')
        const last = frames.at(-1)
        assert.equal(last.type, 'done')
        assert.equal(last.reply.messageId, data.messageId)
        const parts = frames.filter(frame => frame.type === 'delta')
        // The unconfigured-preferences response fits in a single 12-character frame.
        assert.ok(parts.length > 1 || (parts.length === 1 && last.reply.text.length <= 12))
        assert.equal(parts.map(part => part.text).join(''), last.reply.text)
        if (disconnect) {
          disconnect = false
          const prefix = [frames[0], parts[0]].map(frame => JSON.stringify(frame) + '\n').join('')
          onChunk({ data: new TextEncoder().encode(prefix).buffer })
          return fail({ errMsg: 'request:fail 验收模拟断流' })
        }
        success({ statusCode: res.status, data: new ArrayBuffer(0) })
      }
      read().catch(error => { trace.error = error; fail({ errMsg: error.message }) })
      return { onChunkReceived(fn) { onChunk = fn }, abort() { controller.abort() } }
    },
    async plain({ method, url, header, data, success, fail }) {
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
    const render = chat.setData.bind(chat)
    chat.setData = (patch, callback) => {
      if (patch.streamText) painted.push(patch.streamText)
      render(patch)
      callback?.()
    }
    async function ask(question, kind = 'text') {
      await chat.send(question)
      if (streams.at(-1)?.error) throw streams.at(-1).error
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
    if (compareOnly) {
      wx.canIUse = key => key === 'request.object.enableChunked'
      const dinner = await ask('今晚有什么饭', 'offers')
      assert.equal(dinner.offers.length, 2)
      const estimate = await ask('前两个各来两份多少钱', 'offers')
      assert.match(estimate.text, /各 2 份合计 60\.00 元/)
      assert.equal(snapshot(), before, '比价不能产生草稿或扣减库存')
      const orderState = () => sql('SELECT (SELECT count(*) FROM board.meal_order), array_agg(remaining_qty ORDER BY id) FROM board.meal_offer')
      const unchanged = orderState()
      for (const [text, kind] of [['不订了，查我的订单', 'orders'], ['我先不下单了，看看今天有什么饭', 'offers']]) {
        const quote = await ask('帮我订明天午餐一份番茄牛腩饭', 'draft')
        assert.ok(quote.draft.draftId)
        const index = chat.data.turns.length - 1
        const reply = await ask(text, kind)
        assert.match(reply.text, /已收起刚才的草稿/)
        assert.equal(chat.data.turns[index].draft, null)
        assert.match(chat.data.turns[index].text, /已放弃/)
        assert.equal(orderState(), unchanged, '查单和放弃不能生成订单或改库存')
      }
      // 两个独立会话分别复现首句已说“一个”和追问后只回复数字。模拟用户确认新会话，不点提交。
      wx.showModal = ({ success }) => success({ confirm: true })
      const tomorrow = sql(`SELECT date '${today}' + 1`)
      const draftCount = () => Number(sql('SELECT count(*) FROM board.order_draft'))
      const baseline = draftCount()
      const checkNoodles = ({ draft }) => {
        assert.ok(draft.draftId)
        assert.equal(draft.title, '清淡丝瓜鸡蛋面')
        assert.equal(draft.serviceDate, tomorrow)
        assert.equal(draft.slot, 'dinner')
        assert.equal(draft.qty, 1)
        assert.equal(draft.totalFen, 1400)
      }
      chat.newConversation()
      const direct = await ask('帮我预订一个清淡丝瓜鸡蛋面 明天晚上要', 'draft')
      checkNoodles(direct)
      assert.equal(draftCount(), baseline + 1)
      chat.newConversation()
      const menu = await ask('明晚有什么饭', 'offers')
      const noodles = menu.offers.find(row => row.title === '清淡丝瓜鸡蛋面')
      assert.ok(noodles?.offerId, '菜单必须展示明晚的丝瓜面卡片')
      assert.notEqual(menu.conversationId, direct.conversationId)
      const pending = await ask('我要清淡丝瓜鸡蛋面', 'clarify')
      assert.equal(pending.conversationId, menu.conversationId)
      assert.match(pending.text, /几份|份数/)
      assert.equal(draftCount(), baseline + 1, '追问不能创建草稿')
      const completed = await ask('1', 'draft')
      assert.ok(pending.conversationId)
      assert.equal(completed.conversationId, pending.conversationId)
      assert.notEqual(completed.messageId, pending.messageId)
      checkNoodles(completed)
      assert.equal(completed.draft.offerId, noodles.offerId, '补充份数应沿用菜单卡片的报价')
      assert.equal(draftCount(), baseline + 2, '补充份数只创建一张草稿')
      assert.equal(orderState(), unchanged, '创建草稿不能生成正式订单或扣减库存')
      console.log('预订一个和菜单点名后回复 1 均生成明晚 1 份清淡丝瓜鸡蛋面的报价，正式订单和库存不变。')
      console.log('菜单比较、明确放弃并查单、明确放弃并看菜单通过。原卡片已收起，正式订单和库存不变。')
      return
    }
    const live = await ask('明天有什么饭', 'offers')
    const selection = tap({ index: chat.data.turns.length - 1, id: live.offers[0].offerId })
    chat.startBooking(selection)
    chat.stepQty(tap({ delta: 1 }))
    assert.equal(chat.data.booking.qty, 2)
    assert.equal(streams.length, 0)
    wx.canIUse = key => key === 'request.object.enableChunked'
    const history = await ask('昨天有什么饭')
    assert.equal(streams.length, 1)
    assert.ok(painted.some(part => history.text.startsWith(part) && part.length < history.text.length))
    assert.equal(chat.data.streamText, '')
    assert.match(history.text, /午餐.*番茄牛腩饭.*23\.50\s*元.*\n晚餐.*红烧猪脚饭.*19\.50/)
    chat.startBooking(selection)
    assert.equal(chat.data.booking, null)
    assert.match((await ask('第一份多少钱')).text, /23\.50/)
    assert.doesNotMatch((await ask('那晚餐呢')).text, /番茄/)
    assert.match((await ask('来一份')).text, /不能预订/)
    assert.match((await ask('没别的了')).text, /晚餐.*看完/)
    disconnect = true
    await chat.send('明天有什么饭')
    if (streams.at(-1)?.error) throw streams.at(-1).error
    assert.ok(chat.data.canRetry)
    assert.equal(chat.data.streamText, '')
    assert.equal(chat.data.turns.at(-1).role, 'user')
    await chat.retry()
    if (streams.at(-1)?.error) throw streams.at(-1).error
    const next = chat.data.turns.at(-1)
    assert.equal(next.kind, 'offers', chat.data.error)
    assert.equal(streams.at(-1).id, streams.at(-2).id)
    assert.equal(chat.data.turns.filter(row => row.messageId === next.messageId).length, 2)
    assert.equal(next.offers[0].unitPriceFen, 1800)
    chat.startBooking(tap({ index: chat.data.turns.length - 1, id: next.offers[0].offerId }))
    assert.equal(chat.data.booking.qty, 1)
    await verifyPreferences(chat, ask, streams, () => { disconnect = true })
    assert.equal(snapshot(), before)
    console.log('双账号偏好验收通过。12 次流式请求验证主动保存、跨对话荐餐、修改断流重试、切换住户隔离及确认清空。')
    console.log('隔离库流式聊天通过。逐帧拼接、页面增量显示和断流同号重试正常。跨日同名菜、单价、售罄、追问、旧选择及恢复选餐正常，草稿、订单和库存均未改变。')
  } finally {
    java.reset()
    delete global.wx
    delete global.Page
  }
}

const options = {
  prepareAgent: startKnowledgeAgent, clock: new Date().toISOString(),
  backendEnv: { APP_PHONE_DEMO_ENABLED: 'true', APP_PHONE_DEMO_PASSWORD: password },
}
// 两个用例各自获得独立的临时数据库，聊天额度和草稿互不干扰。
await withEnvironment(args => exercise(args, true), options)
await withEnvironment(args => exercise(args), options)
