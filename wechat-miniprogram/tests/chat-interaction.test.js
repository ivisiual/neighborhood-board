const test = require('node:test');
const assert = require('node:assert/strict');
const java = require('../miniprogram/java-client');
const model = require('../miniprogram/chat-model');
let definition;
global.Page = value => { definition = value; };
global.wx = { getDeviceInfo: () => ({ platform: 'devtools' }) };
require('../miniprogram/pages/chat/index');
const tap = dataset => ({ currentTarget: { dataset } });
function page(params = {}) {
  const view = { ...definition, data: structuredClone(definition.data), setData(patch) { Object.assign(this.data, patch); } };
  view.onLoad(params);
  return view;
}
test('规则原文晚于新回复返回时，两条消息和已展开的原文均保留', async t => {
  t.mock.method(java, 'getMe', async () => ({ status: 'approved', allowedActions: ['chat.send'] }));
  const view = page();
  await view.onShow();
  const initial = model.present({ kind: 'sources', messageId: 'first', text: '查看取餐规则', citations: [{ docId: 'rule', version: 1, section: '取餐' }] });
  view.setData({ turns: [initial] });
  let resolve;
  t.mock.method(java, 'knowledge', () => new Promise(done => { resolve = done; }));
  t.mock.method(java, 'sendMessage', async body => ({ ...body, kind: 'text', text: '第二条回复' }));
  const opened = view.openCitation(tap({ index: 0, cite: 0 }));
  await view.send('第二个问题');
  resolve({ docId: 'rule', version: 1, title: '取餐规则', sections: [{ section: '取餐', text: '北门自取' }] });
  await opened;
  assert.equal(view.data.turns.at(-1).text, '第二条回复');
  assert.equal(view.data.turns[0].citations[0].body, '北门自取');
});
test('点午餐候选只打开选择，按所选餐别和余量生成草稿', async t => {
  const config = require('../miniprogram/config');
  config.offlineDemo = true;
  t.after(() => { config.offlineDemo = false; });
  const view = page({ sample: '1' });
  await view.send('今晚有什么饭');
  const idx = 1, offer = view.data.turns[idx].offers[0];
  view.startBooking(tap({ index: idx, id: offer.offerId }));
  assert.equal(view.data.turns.length, 2);
  view.chooseSlot(tap({ slot: 'lunch' }));
  view.stepQty(tap({ delta: 1 }));
  await view.requestDraft();
  assert.deepEqual([view.data.turns.at(-1).draft.slot, view.data.turns.at(-1).draft.qty], ['lunch', 2]);
  assert.equal(view.session.orders.length, 0);
});
test('点击快捷操作保留输入草稿，键盘发送采用本次确认值', async t => {
  const config = require('../miniprogram/config');
  config.offlineDemo = true;
  t.after(() => { config.offlineDemo = false; });
  const view = page({ sample: '1' });
  view.edit({detail:{value:'还在写'}});
  await view.send(tap({ text:'怎么取餐' }));
  assert.equal(view.data.draft, '还在写');
  await view.send({type:'confirm',detail:{value:'今晚有什么饭'},currentTarget:{dataset:{}}});
  assert.equal(view.data.turns.at(-2).text,'今晚有什么饭');
});

test('阅读旧消息时保留滚动位置，点击最新消息恢复跟随', async t => {
  const config = require('../miniprogram/config');
  config.offlineDemo = true;
  t.after(() => { config.offlineDemo = false; });
  const view = page({ sample: '1' });
  view.threadHeight = 450;
  view.touchThread();
  view.scrollThread({ detail: { scrollHeight: 1300, scrollTop: 100 } });
  const previousAnchor = view.data.anchor;
  view.received({ turns: [{ id: 'new', text: '新消息' }] });
  assert.equal(view.data.anchor, previousAnchor);
  assert.equal(view.data.unseen, true);
  view.jumpLatest();
  assert.notEqual(view.data.anchor, previousAnchor);
  assert.equal(view.data.unseen, false);
});

test('获批住户按版本读取 sources 原文，撤回后收起旧正文，fallback 没有引用入口', async t => {
  const config = require('../miniprogram/config');
  const community = config.communityCode;
  config.communityCode = 'D001';
  java.reset();
  t.after(() => { java.reset(); config.communityCode = community; });
  const originalWx = global.wx;
  global.wx = { ...originalWx, login({ success }) { success({ code: 'test-code' }); } };
  t.after(() => { global.wx = originalWx; });
  const cite = { docId: '10000000-0000-4000-8000-000000000001', version: 3, section: '交接地点', title: '赴约与现场交接（示例）', quote: '摘要' };
  const sourcePath = '/api/v1/knowledge/' + cite.docId + '/versions/3';
  let reads = 0;
  let withdrawn = false;
  java.setTransport(async req => {
    if (req.path === '/api/v1/auth/wechat') {
      assert.equal(req.data.communityCode, 'D001');
      return { body: { accessToken: 'fixture' } };
    }
    assert.equal(req.header.Authorization, 'Bearer fixture');
    if (req.path === '/api/v1/me') return { body: { status: 'approved', allowedActions: ['chat.send'] } };
    if (req.path === '/api/v1/chat/messages') return { body: {
      conversationId: 'thread', messageId: req.data.messageId, kind: withdrawn ? 'fallback' : 'sources',
      text: withdrawn ? '请联系管理员' : '请查看交接规则', citations: [cite]
    } };
    assert.equal(req.path, sourcePath);
    assert.equal(req.method, 'GET');
    reads++;
    if (withdrawn) throw Object.assign(new Error('规则已撤回'), { status: 404 });
    return { body: { docId: cite.docId, version: 3, title: cite.title, sections: [{ section: cite.section, text: '请在约定的公共地点交接。' }] } };
  });
  const view = page();
  await view.onShow();
  await view.send('在哪里交接？');
  const first = tap({ index: 1, cite: 0 });
  await view.openCitation(first);
  assert.equal(view.data.turns[1].citations[0].body, '请在约定的公共地点交接。');
  assert.equal(view.data.turns[1].citations[0].note, cite.title);
  await view.openCitation(first);
  withdrawn = true;
  await view.openCitation(first);
  assert.equal(view.data.turns[1].citations[0].missing, true);
  assert.match(view.data.turns[1].citations[0].body, /已撤回/);
  await view.send('有新规则吗？');
  assert.deepEqual(view.data.turns.at(-1).citations, []);
  await view.openCitation(tap({ index: 3, cite: 0 }));
  assert.equal(reads, 2);
});

test('同名餐食按卡片编号建草稿，丢包和双击重试只用原键', async t => {
  const dayOne = { offerId: 'offer-1', title: '番茄牛腩饭', serviceDate: '2026-12-05', slots: ['dinner'], remainingQty: 3 };
  const dayTwo = { ...dayOne, offerId: 'offer-2', serviceDate: '2026-12-11' };
  const view = page();
  view.setData({ canChat: true, canBook: true, turns: [{ role: 'assistant', offers: [dayOne, dayTwo] }] });
  const calls = [];
  let finish;
  t.mock.method(java, 'createDraft', async (body, key) => {
    calls.push({ body, key });
    if (calls.length === 1) throw new Error('回包丢失');
    return new Promise(resolve => { finish = resolve; });
  });
  t.mock.method(java, 'sendMessage', () => assert.fail('卡片选择应保留报价编号'));
  view.startBooking(tap({ index: 0, id: dayTwo.offerId }));
  await view.requestDraft();
  assert.equal(view.data.booking.id, dayTwo.offerId);
  assert.equal(view.data.turns.length, 1);
  const retry = view.requestDraft();
  await view.requestDraft();
  assert.equal(calls.length, 2);
  assert.deepEqual(calls[0].body, { offerId: dayTwo.offerId, slot: 'dinner', qty: 1 });
  assert.ok(calls[0].key);
  assert.deepEqual(calls[1], calls[0]);
  finish({ ...dayTwo, draftId: 'draft-2', slot: 'dinner', qty: 1, source: 'manual' });
  await retry;
  assert.equal(view.data.booking, null);
  assert.equal(view.data.turns.at(-1).draft.offerId, dayTwo.offerId);
  assert.equal(view.data.turns.at(-1).draft.serviceDate, dayTwo.serviceDate);
});

test('收到真实异步回包时，手指刚上滑及桌面滚轮阅读均保留位置', async t => {
  t.mock.method(java,'getMe',async()=>({status:'approved',allowedActions:['chat.send']}));
  let reply;
  t.mock.method(java,'sendMessage',body=>new Promise(resolve=>{reply=()=>resolve({...body,kind:'text',text:'已收到'});}));
  for (const gesture of ['touch','wheel']) {
    const view=page();
    await view.onShow();
    view.threadHeight=400;
    const pending=view.send('闲置塑料杯');
    const before=view.data.anchor;
    if (gesture==='touch') view.touchThread();
    else {
      view.scrollThread({detail:{scrollHeight:1200,scrollTop:800}});
      view.scrollThread({detail:{scrollHeight:1200,scrollTop:210}});
    }
    reply();
    await pending;
    assert.equal(view.data.anchor,before,gesture);
    assert.equal(view.data.unseen,true,gesture);
    view.jumpLatest();
    assert.equal(view.data.unseen,false);
  }
});

test('消息回包丢失会恢复原问题，重试复用同一编号并保留另写的草稿', async t => {
  t.mock.method(java,'getMe',async()=>({status:'approved',allowedActions:['chat.send']}));
  const calls=[];
  let failed=true;
  t.mock.method(java,'sendMessage',async body=>{
    calls.push(body);
    if (failed) throw new Error('网络中断');
    return {...body,kind:'text',text:'查询完成',conversationId:'stable'};
  });
  const view=page(); await view.onShow();
  view.edit({detail:{value:'过去十天有没有人卖猪脚饭？'}});
  await view.send();
  assert.equal(view.data.draft,'过去十天有没有人卖猪脚饭？');
  assert.equal(view.data.canRetry,true);
  await view.retry();
  assert.equal(view.data.draft,calls[0].text);
  view.edit({detail:{value:'我还想问下周末的活动'}});
  failed=false;
  await view.retry();
  assert.deepEqual(calls[0],calls[1]); assert.deepEqual(calls[0],calls[2]);
  assert.equal(view.data.draft,'我还想问下周末的活动');
  assert.equal(view.session.pending,null);
  assert.deepEqual(view.data.turns.map(r=>r.role),['user','assistant']);
});

test('暂停订餐时错误栏保留重试和订单入口；成功后报价卡只显示订单状态', t => {
  const fs=require('node:fs'), path=require('node:path');
  const template=fs.readFileSync(path.join(__dirname,'../miniprogram/pages/chat/index.wxml'),'utf8');
  assert.match(template,/wx:if="{{mode==='real' && canBook}}"[^>]*bindtap="openResident">手动预订/);
  assert.match(template,/wx:if="{{canRetry && \(mode==='demo' \|\| canChat\)}}"[^>]*bindtap="retry"/);
  assert.match(template,/bindtap="quickOrders">我的订单/);
  const view=page();
  const draft=model.demoDraft({qty:1,slot:'dinner'}), order={...model.demoOrder(draft),demo:false};
  view.setData({turns:[model.present({kind:'draft',text:'请确认。',draft})]});
  view.attachOrder(0,order);
  assert.equal(view.data.turns[0].draft,null);
  assert.equal(view.data.turns[0].order.orderId,order.orderId);
  assert.match(view.data.turns[0].text,/订单已提交/);
  assert.doesNotMatch(view.data.turns[0].text,/请确认|待确认/);
});
