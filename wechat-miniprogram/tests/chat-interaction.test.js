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

test('键盘确认后连点发送只请求一次，不提示空输入；等待时确认的新内容留在输入框', async t => {
  const original = global.wx, toasts = [];
  global.wx = { ...original, showToast: e => toasts.push(e.title) };
  t.after(()=>{global.wx=original;});
  t.mock.method(java,'getMe',async()=>({status:'approved',allowedActions:['chat.send']}));
  let respond;
  const send = t.mock.method(java,'sendMessage',body=>new Promise(resolve=>{
    respond=()=>resolve({...body,kind:'text',text:'收到'});
  }));
  const view=page();
  await view.onShow();
  const confirm = value => view.send({type:'confirm',detail:{value},currentTarget:{dataset:{}}});
  view.edit({detail:{value:'晚'}}); // 拼音最后一字可能只出现在 confirm 事件里
  const pending = confirm('晚饭');
  await view.send(tap({}));
  await confirm('晚饭');
  assert.deepEqual(toasts,[]);
  assert.equal(view.data.draft,'');
  await confirm('再看看早饭');
  respond();
  await pending;
  assert.equal(send.mock.callCount(),1);
  assert.equal(view.data.turns[0].text,'晚饭');
  assert.equal(view.data.draft,'再看看早饭');
  assert.equal(view.data.canSend,true);
});

test('从后台回来按原编号重试，旧请求即使迟到也不能篡改新会话或解除新发送锁',async t=>{
  t.mock.method(java,'getMe',async()=>({status:'approved',allowedActions:['chat.send']}));
  const calls=[];
  t.mock.method(java,'sendMessage',body=>new Promise(resolve=>calls.push({body,resolve})));
  const view=page(); await view.onShow();
  view.keyboardChange({detail:{height:287}});
  view.edit({detail:{value:'问第一句'}});
  const first=view.send();
  view.edit({detail:{value:'还没发出的第二句'}});
  view.onHide();
  view.keyboardChange({detail:{height:270}});
  await view.onShow();
  assert.equal(view.data.keyboard,0);
  assert.equal(view.data.canRetry,true);
  assert.equal(view.data.sending,false);
  const second=view.retry();
  assert.deepEqual(calls[0].body,calls[1].body);
  calls[0].resolve({...calls[0].body,conversationId:'stale',kind:'text',text:'过时回复'});
  await first;
  assert.equal(view.data.sending,true);
  assert.equal(view.session.conversationId,'');
  calls[1].resolve({...calls[1].body,conversationId:'current',kind:'text',text:'新回复'});
  await second;
  assert.equal(view.data.draft,'还没发出的第二句');
  assert.deepEqual(view.data.turns.map(turn=>turn.text),['问第一句','新回复']);
});

test('普通接口返回错误的消息号或会话号时拒收，原问题还能重试',async t=>{
  t.mock.method(java,'getMe',async()=>({status:'approved',allowedActions:['chat.send']}));
  const replies=[{conversationId:'thread'}, {messageId:'unrelated'}, {conversationId:'other'}, {}];
  const send=t.mock.method(java,'sendMessage',async body=>({...body,kind:'text',text:'回复',...replies.shift()}));
  const view=page(); await view.onShow();
  await view.send('先聊一句');
  await view.send('下一句');
  assert.equal(view.data.canRetry,true);
  await view.retry();
  assert.equal(view.session.conversationId,'thread');
  assert.equal(view.data.canRetry,true);
  await view.retry();
  assert.deepEqual(send.mock.calls[1].arguments[0],send.mock.calls[3].arguments[0]);
  assert.equal(view.data.turns.length,4);
});

async function recoveryPage(t) {
  t.mock.method(java,'getMe',async()=>({status:'approved',allowedActions:['chat.send','drafts.create']}));
  const view=page(); await view.onShow();
  const draft=model.demoDraft();
  const turn=model.present({kind:'draft',messageId:'draft',text:'请确认',draft});
  view.setData({turns:[turn]});
  return {view, draft, order:{...model.demoOrder(draft),demo:false}, button:tap({index:0,draftId:draft.draftId})};
}

test('确认回包串单时保留待回查卡；回查只能认领匹配的订单，不抹去消息重试入口',async t=>{
  const {view,order,button}=await recoveryPage(t);
  t.mock.method(java,'confirmDraft',async()=>({...order,draftId:'other'}));
  t.mock.method(java,'listOrders',async()=>({items:[{...order,draftId:'other',orderId:'other'},order]}));
  t.mock.method(java,'sendMessage',async()=>{throw Error('消息请求中断');});
  await view.submitOrder(button);
  assert.ok(view.data.turns[0].recovery);
  assert.ok(view.data.turns[0].draft);
  await view.send('还有别的菜吗');
  await view.lookupOrder(button);
  assert.equal(view.data.turns[0].order.orderId,order.orderId);
  assert.equal(view.data.canRetry,true);
  assert.match(view.data.error,/消息请求中断/);
});

for (const action of ['createDraft','confirmDraft','listOrders','knowledge']) {
  test('切换账号后丢弃迟到的 '+action+' 结果，清空旧住户内容',async t=>{
    let version=41, finish;
    t.mock.method(java,'sessionVersion',()=>version);
    const {view,draft,order,button}=await recoveryPage(t);
    t.mock.method(java,action,()=>new Promise(resolve=>{finish=resolve;}));
    view.edit({detail:{value:'前住户输入'}});
    let pending;
    if(action==='createDraft') {
      view.setData({booking:{id:draft.offerId,title:draft.title,slot:draft.slot,qty:1}});
      pending=view.requestDraft();
    } else if(action==='confirmDraft') pending=view.submitOrder(button);
    else if(action==='listOrders') {
      view.orderProblem(0,'请回查');
      pending=view.lookupOrder(button);
    } else {
      view.setData({turns:[model.present({kind:'sources',text:'详见原文',citations:[{docId:'doc',version:1,section:'说明'}]})]});
      pending=view.openCitation(tap({index:0,cite:0}));
    }
    version++;
    finish({createDraft:draft,confirmDraft:order,listOrders:{items:[order]},
      knowledge:{docId:'doc',version:1,sections:[{section:'说明',text:'旧原文'}]}}[action]);
    await pending;
    assert.deepEqual(view.data.turns,[]);
    assert.equal(view.data.draft,'');
    assert.equal(view.data.saving,false);
    assert.equal(view.data.canChat,false);
  });
}

test('账号已切换或住户资格失效后，回查不得用新账号查询旧草稿或保留旧回执',async t=>{
  let version=9;
  t.mock.method(java,'sessionVersion',()=>version);
  const {view,button}=await recoveryPage(t);
  const list=t.mock.method(java,'listOrders',async()=>{throw Object.assign(Error('已撤权'),{status:403});});
  view.orderProblem(0,'请回查');
  version++;
  await view.lookupOrder(button);
  assert.equal(list.mock.callCount(),0);
  assert.deepEqual(view.data.turns,[]);
  await view.onShow();
  const draft = model.demoDraft();
  view.setData({turns:[{draft,recovery:'请回查'}]});
  await view.lookupOrder(tap({index:0,draftId:draft.draftId}));
  assert.equal(view.data.realStatus,'restricted');
  assert.deepEqual(view.data.turns,[]);
});

test('换账号后同位置展示另一份草稿，旧点击和缺少编号的点击都不能确认、放弃或回查新草稿',async t=>{
  let version=1;
  t.mock.method(java,'sessionVersion',()=>version);
  const {view,button}=await recoveryPage(t);
  version++;
  await view.onShow();
  const draft=model.demoDraft();
  const current=tap({index:'0',draftId:draft.draftId});
  const confirm=t.mock.method(java,'confirmDraft',async()=>{throw Error('确认中断');});
  const list=t.mock.method(java,'listOrders',async()=>({items:[{...model.demoOrder(draft),demo:false}]}));
  const turn=model.present({kind:'draft',draft,text:'新住户的草稿'});
  view.setData({turns:[turn]});
  for (const wrong of [button,tap({index:0}),tap({index:'',draftId:draft.draftId})]) {
    await view.submitOrder(wrong);
    view.dropDraft(wrong);
    assert.equal(view.data.turns[0],turn);
  }
  assert.equal(confirm.mock.callCount(),0);
  assert.deepEqual(Object.keys(view.confirmKeys),[]);
  await view.submitOrder(current);
  assert.equal(confirm.mock.callCount(),1);
  assert.equal(view.data.turns[0].recovery,'确认中断');
  await view.lookupOrder(button);
  await view.lookupOrder(tap({index:0}));
  assert.equal(list.mock.callCount(),0);
  await view.lookupOrder(current);
  assert.equal(list.mock.callCount(),1);
  assert.equal(view.data.turns[0].order.draftId,draft.draftId);
});

test('明确过期、截单、剩余不足和报价变更不应陷入无限回查，其他草稿仍能确认',async t=>{
  const {view,draft,button}=await recoveryPage(t);
  const codes=['DRAFT_EXPIRED','CUTOFF_REACHED','OUT_OF_STOCK','TERMS_CHANGED'];
  const other=model.present({kind:'draft',draft:model.demoDraft(),text:'其他草稿'});
  t.mock.method(java,'confirmDraft',async()=>{throw Object.assign(Error('无法确认'),{code:codes.shift()});});
  while (codes.length) {
    view.setData({turns:[model.present({kind:'draft',draft,text:'请核对'}),other]});
    await view.submitOrder(button);
    assert.equal(view.data.turns[0].draft,null);
    assert.match(view.data.turns[0].text,/未下单/);
    assert.ok(!view.data.turns[0].recovery);
    assert.equal(view.data.turns[1],other);
  }
});

test('新对话确认框连点只打开一次，切后台后的旧确认失效',async t=>{
  const {view,dialogs}=await preferencePage(t);
  await view.send('你好');
  view.newConversation(); view.newConversation();
  assert.equal(dialogs.length,1);
  view.onHide(); await view.onShow();
  view.newConversation();
  await dialogs[0].success({confirm:true});
  assert.equal(view.data.turns.length,2);
  await dialogs[1].success({confirm:true});
  assert.equal(view.data.turns.length,0);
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
  await java.loginWechat();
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

test('正文原帖卡仅接收居民 text 回复，去重、校验编号并保留前三条', () => {
  const make = n => ({postId:'00000000-0000-4000-8000-'+String(n).padStart(12,'0'), title:'闲置' + n, quote:'可自取', createdAt:'2026-12-05T01:30:00Z'});
  const reply = {kind:'text', postReferences:[{...make(9),postId:'../../admin'},make(1),make(1),make(2),make(3),make(4)]};
  const view = model.present(reply);
  assert.deepEqual(view.postReferences.map(r=>r.title), ['闲置1','闲置2','闲置3']);
  assert.equal(view.postReferences[0].published, '2026-12-05 09:30');
  assert.equal(view.postReferences[1].quote, '可自取');
  assert.deepEqual(model.present({...reply,kind:'fallback'}).postReferences,[]);
  assert.deepEqual(model.present(reply,{demo:true}).postReferences,[]);
  assert.deepEqual(model.present({kind:'text',postReferences:null}).postReferences,[]);
});

test('点击引用用当前住户重读原帖；网络可重试，下架或撤权清除历史摘录', async t => {
  const board = require('../miniprogram/resident-board');
  const source = {postId:'00000000-0000-4000-8000-000000000091', title:'旧桌', quote:'两把椅子', createdAt:'2026-12-05T12:00:00+08:00'};
  let status = 'approved';
  t.mock.method(java,'getMe',async()=>({status,allowedActions:['chat.send']}));
  const view=page();
  await view.onShow();
  const oldWx=global.wx, routes=[];
  global.wx={...oldWx,navigateTo:({url})=>routes.push(url)};
  t.after(()=>{global.wx=oldWx;});
  let problem=502, calls=0;
  t.mock.method(board,'getPost',async id=>{
    assert.equal(id,source.postId);
    calls++;
    if (problem) throw Object.assign(new Error('暂不可用'),{status:problem});
    return {postId:id};
  });
  const makeTurn=()=>model.present({kind:'text',text:'旧桌：两把椅子',postReferences:[source]});
  view.setData({turns:[makeTurn()]});
  const button=tap({index:0,ref:0});
  await view.openPostReference(button);
  assert.match(view.data.turns[0].postReferences[0].problem,/重试/);
  assert.equal(routes.length,0);
  problem=0;
  await view.openPostReference(button);
  assert.deepEqual(routes,['/pages/detail/index?id='+source.postId]);
  problem=404;
  await view.openPostReference(button);
  const stored=view.data.turns[0];
  assert.equal(stored.postReferences[0].unavailable,true);
  assert.doesNotMatch(JSON.stringify(stored),/旧桌|两把椅子/);
  await view.openPostReference(button);
  assert.equal(calls,3);
  view.setData({turns:[makeTurn()]});
  status='revoked'; problem=403;
  await view.openPostReference(button);
  assert.equal(view.data.realStatus,'restricted');
  assert.deepEqual(view.data.turns,[]);
  assert.equal(routes.length,1);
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

test('失败后点别的快捷问题不把旧指令留在发送框，旧消息保留并标明未收到回复',async t=>{
  const {view,sent}=await preferencePage(t,(_,count)=>{
    if(count===1) throw Error('断开连接');
    return {text:'社区规则如下'};
  });
  view.edit({detail:{value:'帮我订一份饭'}});
  await view.send();
  assert.equal(view.data.draft,'帮我订一份饭');
  await view.send(tap({text:'社区规则'}));
  assert.equal(view.data.draft,'');
  assert.equal(view.data.canSend,false);
  assert.equal(view.data.turns[0].unanswered,true);
  assert.equal(view.data.turns[0].text,'帮我订一份饭');
  await view.send(tap({}));
  assert.deepEqual(sent.map(item=>item.text),['帮我订一份饭','社区规则']);
});

test('输入的草稿碰巧等于失败的快捷词，重试成功时仍保留手动输入的原文',async t=>{
  const {view,sent}=await preferencePage(t,(_,count)=>{
    if(count===1) throw Error('断开连接');
    return {text:'菜单'};
  });
  view.edit({detail:{value:' 今晚有什么饭  '}});
  await view.send(tap({text:'今晚有什么饭'}));
  await view.retry(tap({messageId:sent[0].messageId}));
  assert.deepEqual(sent[1],sent[0]);
  assert.equal(view.data.turns.length,2);
  assert.equal(view.data.draft,' 今晚有什么饭  ');
  assert.equal(view.data.canSend,true);
});

test('改写原问题后换题失败，旧重试按钮不能误发另一条；新会话同一句也不能复用旧重试',async t=>{
  const {view,sent,dialogs}=await preferencePage(t,()=>{throw Error('网络超时');});
  view.edit({detail:{value:'今天卖得好的餐食'}});
  await view.send();
  const old=tap({messageId:sent[0].messageId});
  view.edit({detail:{value:'昨天卖得好的餐食'}});
  await view.send();
  assert.notEqual(sent[1].messageId,sent[0].messageId);
  await view.retry(old);
  assert.equal(sent.length,2);
  const current=tap({messageId:sent[1].messageId});
  await view.retry(current);
  assert.deepEqual(sent[2],sent[1]);
  assert.equal(view.data.draft,'昨天卖得好的餐食');
  view.newConversation();
  dialogs[0].success({confirm:true});
  assert.equal(view.data.canRetry,false);
  assert.equal(view.session.pending,null);
  await view.send('昨天卖得好的餐食');
  assert.notEqual(sent[3].messageId,sent[1].messageId);
  await view.retry(current);
  assert.equal(sent.length,4);
});

test('回复未到时主动清空了输入框，切后台中断和回前台重试失败都不恢复已删的文字',async t=>{
  let finish;
  const {view,sent}=await preferencePage(t,(_,count)=>{
    if(count===1)return new Promise(resolve=>{finish=resolve;});
    throw Error('网络超时');
  });
  view.edit({detail:{value:'原提问'}});
  const first=view.send();
  view.edit({detail:{value:'待修改'}});
  view.edit({detail:{value:''}});
  view.onHide();
  finish({text:'迟到的回复'});
  await first;
  await view.onShow();
  assert.equal(view.data.draft,'');
  assert.equal(view.data.canSend,false);
  assert.equal(view.data.canRetry,true);
  await view.retry(tap({messageId:sent[0].messageId}));
  assert.deepEqual(sent[1],sent[0]);
  assert.equal(view.data.draft,'');
});

test('新对话及清空偏好弹窗打开后发生了编辑，旧确认不能清除新草稿或新选择',async t=>{
  const {view,sent,dialogs}=await preferencePage(t,()=>({}));
  await view.openPreferences();
  view.newConversation();
  view.edit({detail:{value:'刚写好的新问题'}});
  await dialogs.shift().success({confirm:true});
  assert.equal(view.data.draft,'刚写好的新问题');
  assert.equal(view.data.turns.length,2);
  view.clearPreferences();
  view.togglePreference(tap({label:'不吃辣'}));
  await dialogs.shift().success({confirm:true});
  assert.equal(sent.length,1);
  assert.match(view.data.preferenceEditor.selection,/不吃辣/);
});

test('新对话弹窗打开后订单进入待回查状态，旧确认不能抹去待回查的卡片',async t=>{
  const {view,dialogs}=await preferencePage(t,()=>({}));
  view.setData({turns:[model.present({kind:'draft',draft:model.demoDraft(),text:'请核对'})]});
  view.newConversation();
  view.orderProblem(0,'确认未收到回复');
  await dialogs[0].success({confirm:true});
  assert.equal(view.data.turns[0]?.recovery,'确认未收到回复');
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

test('助手选餐在核对前按分显示份数合计，售罄和上限有效', () => {
  const view = page();
  const offer = {offerId:'meal', unitPriceFen:1685, remainingQty:2, slots:['lunch']};
  view.setData({mode:'real',canChat:true,canBook:true,turns:[{offers:[offer]}]});
  view.startBooking(tap({index:0,id:'meal'}));
  assert.equal(view.data.booking.totalLabel, '16.85 元');
  view.stepQty(tap({delta:1}));
  view.stepQty(tap({delta:1}));
  assert.equal(view.data.booking.totalLabel,'33.70 元');
  view.closeBooking();
  offer.remainingQty=0;
  view.startBooking(tap({index:0,id:'meal'}));
  assert.equal(view.data.booking,null);
});

test('社区规则入口通过审核后只提问一次，按已发布引用读取原文，返回后不重复提问', async t => {
  let allowed = false;
  const questions = [];
  t.mock.method(java,'getMe', async () => ({status:'approved',allowedActions:allowed?['chat.send']:[]}));
  t.mock.method(java,'sendMessage',async body=>{
    questions.push(body.text);
    return {...body, kind:'sources', text:'请查看本区规定', citations:[{docId:'rule',version:4,section:'交接',title:'住户须知'}]};
  });
  t.mock.method(java,'knowledge',async (docId,version)=>{
    assert.equal(docId,'rule');
    assert.equal(version,4);
    return {docId,version,title:'住户须知',sections:[{section:'交接',text:'以最新取餐点为准'}]};
  });
  const view = page({topic:'rules'});
  await view.onShow();
  assert.deepEqual(questions,[]);
  allowed=true;
  await view.refreshAccess();
  assert.deepEqual(questions,['社区规则']);
  await view.openCitation(tap({index:1,cite:0}));
  assert.equal(view.data.turns[1].citations[0].body,'以最新取餐点为准');
  view.onHide(); await view.onShow();
  assert.equal(questions.length,1);
});

test('社区规则网络失败可重试同一条问题，兜底消息不带原文',async t=>{
  const ids=[];
  t.mock.method(java,'getMe',async()=>({status:'approved',allowedActions:['chat.send']}));
  t.mock.method(java,'sendMessage',async body=>{
    ids.push(body.messageId);
    if(ids.length===1) throw Error('服务暂不可用');
    return {...body,kind:'fallback',citations:[{title:'旧资料'}],text:'暂时无法回答'};
  });
  const view=page({topic:'rules'});
  await view.onShow();
  assert.equal(view.data.canRetry,true);
  await view.retry();
  assert.equal(ids.length,2);
  assert.equal(ids[0],ids[1]);
  assert.equal(view.data.turns.length,2);
  assert.deepEqual(view.data.turns[1].citations,[]);
});

test('兜底里的规则按钮按原意提问，社区规则可追问具体主题且不补本地引用', async t => {
  const sent = [];
  t.mock.method(java,'getMe',async()=>({status:'approved',allowedActions:['chat.send']}));
  t.mock.method(java,'sendMessage',async body=>{
    sent.push(body.text);
    return {...body,kind:'fallback',text:'暂时没有匹配的说明',actions:['rules','contact_admin']};
  });
  const view = page();
  await view.onShow();
  await view.send('请帮忙');
  const invoke = action => view.fallbackAction(tap({action:action.id,text:action.text}));
  await invoke(view.data.turns[1].actions[0]);
  assert.deepEqual(sent, ['请帮忙','社区规则']);
  const answer = view.data.turns[3];
  assert.deepEqual(answer.citations,[]);
  assert.deepEqual(answer.actions.map(a=>a.label),['发帖规定','留言隐私','现场交接','联系管理员']);
  await invoke(answer.actions[1]);
  assert.equal(sent[2],'匿名留言谁能看见我的房间号');
  assert.equal(model.present({actions:['rules']},{demo:true}).actions[0].text,'怎么取餐');
});

function receiptPage(t) {
  t.mock.method(java, 'getMe', async () => ({ status: 'approved', allowedActions: ['chat.send'] }));
  const view = page();
  const order = { ...model.demoOrder(model.demoDraft({ qty: 1, slot: 'dinner' })), demo: false, status: 'SUBMITTED' };
  view.data.turns = [{ id: 'receipt' }, model.present({ kind: 'orders', orders: [order] })];
  view.attachOrder(0, order);
  return { view, order };
}

test('从我的订单返回后，一次查询同步聊天回执和历史订单卡，保留新消息', async t => {
  const { view, order } = receiptPage(t);
  let resolve;
  const pending = new Promise(done => { resolve = done; });
  const list = t.mock.method(java, 'listOrders', () => pending);
  const shown = view.onShow();
  await new Promise(done => setImmediate(done));
  view.setData({ turns: [...view.data.turns, { text: '后来的一条消息' }] });
  resolve({ items: [{ ...order, status: 'CANCELLED' }] });
  await shown;
  assert.equal(list.mock.callCount(), 1);
  assert.match(view.data.turns[0].text, /已取消/);
  assert.equal(view.data.turns[1].orders[0].statusLabel, '已取消');
  assert.equal(view.data.turns[2].text, '后来的一条消息');
  view.onHide();
  await view.onShow();
  assert.equal(list.mock.callCount(), 1, '终态不应再请求');
});

test('订单刷新失败或目标单不在首页时标明旧记录，服务恢复后更新', async t => {
  const { view, order } = receiptPage(t);
  const list = t.mock.method(java, 'listOrders', async () => { throw Error('断网'); });
  await view.onShow();
  assert.match(view.data.turns[0].text, /我的订单/);
  assert.match(view.data.turns[1].orders[0].statusLabel, /上次/);
  list.mock.mockImplementation(async () => ({ items: [] }));
  await view.onShow();
  assert.match(view.data.turns[0].order.statusLabel, /上次/);
  list.mock.mockImplementation(async () => ({ items: [{ ...order, status: 'COMPLETED' }] }));
  await view.onShow();
  assert.equal(view.data.turns[0].order.statusLabel, '已完成');
});

test('回查过程中撤权，或重新登录另一个已审核住户，不恢复旧对话', async t => {
  const { view } = receiptPage(t);
  t.mock.method(java, 'listOrders', async () => { throw Object.assign(Error('资格已变更'), { status: 403 }); });
  await view.onShow();
  assert.equal(view.data.realStatus, 'restricted');
  assert.deepEqual(view.data.turns, []);
  view.setData({ turns: [{ text: '仅当前账号可见' }], draft: '未发送' });
  java.reset();
  await view.onShow();
  assert.deepEqual(view.data.turns, []);
  assert.equal(view.data.draft, '');
});

test('页面返回两次，先发的订单回查不能覆盖后来已完成的回执', async t => {
  const { view, order } = receiptPage(t);
  let resolve;
  const pending = new Promise(done => { resolve = done; });
  const list = t.mock.method(java, 'listOrders', () => pending);
  const earlier = view.onShow();
  await new Promise(done => setImmediate(done));
  view.onHide();
  list.mock.mockImplementation(async () => ({ items: [{ ...order, status: 'COMPLETED' }] }));
  await view.onShow();
  resolve({ items: [order] });
  await earlier;
  assert.equal(view.data.turns[0].order.status, 'COMPLETED');
  assert.equal(view.data.turns[1].orders[0].status, 'COMPLETED');
});

test('社区规则 → 昨日只读菜单 → 今日报价，保留原文和换行，不继承旧选择', async t => {
  const history = '昨天的菜单（仅供回顾）\n午餐 · 番茄牛腩饭 16.85 元\n晚餐 · 烤鱼 20.00 元';
  const offer = {offerId:'today', title:'番茄牛腩饭', serviceDate:'2026-12-15', unitPriceFen:1685, slots:['lunch'], remainingQty:4};
  const cite = {docId:'rule', version:1, section:'交接', title:'社区规则'};
  t.mock.method(java,'getMe',async()=>({status:'approved',allowedActions:['chat.send','drafts.create']}));
  t.mock.method(java,'knowledge',async()=>({...cite, sections:[{section:'交接',text:'当面核对'}]}));
  t.mock.method(java,'sendMessage',async body=>{
    const base = {conversationId:'thread', messageId:body.messageId};
    if (body.text==='社区规则') return {...base,kind:'sources',text:'请看规则',citations:[cite]};
    if (body.text==='昨天有什么饭') return {...base,kind:'text',text:history};
    return {...base,kind:'offers',text:'今日供应',offers:[offer]};
  });
  const draft = t.mock.method(java,'createDraft',async()=>{throw Error('不应创建草稿');});
  const view = page({topic:'rules'});
  await view.onShow();
  await view.openCitation(tap({index:1,cite:0}));
  await view.send('昨天有什么饭');
  const past = view.data.turns.at(-1);
  assert.equal(past.text,history);
  assert.deepEqual([past.offers,past.draft,past.actions,past.citations],[[],null,[],[]]);
  assert.equal(view.data.turns[1].citations[0].body,'当面核对');
  await view.send('今天有什么饭');
  const previous = tap({index:5,id:offer.offerId});
  view.startBooking(previous);
  view.stepQty(tap({delta:1}));
  assert.equal(view.data.booking.qty,2);
  await view.send('昨天有什么饭');
  assert.equal(view.data.booking,null);
  view.startBooking(previous);
  await view.requestDraft();
  assert.equal(draft.mock.callCount(),0);
  await view.send('今天有什么饭');
  view.startBooking(tap({index:9,id:offer.offerId}));
  assert.equal(view.data.booking.qty,1);
  assert.equal(view.data.booking.totalLabel,'16.85 元');
});

test('纯文字即使混入旧报价或草稿字段，也不生成预订控件',()=>{
  const turn = model.present({kind:'text',text:'昨天菜单',offers:[{}],draft:{},actions:['offers']});
  assert.deepEqual([turn.offers,turn.draft,turn.actions],[[],null,[]]);
});

async function preferencePage(t, reply) {
  const sent = [];
  const dialogs = [];
  t.mock.method(java, 'getMe', async () => ({ status: 'approved', allowedActions: ['chat.send'] }));
  t.mock.method(java, 'sendMessage', async body => {
    sent.push(body);
    return { ...body, kind: 'text', conversationId: body.conversationId || 'thread-' + sent.length,
      text: '已保存：不吃香菜、偏好清淡。', ...await reply?.(body, sent.length) };
  });
  const original = global.wx;
  global.wx = { ...original, showModal: dialog => dialogs.push(dialog) };
  t.after(() => { global.wx = original; });
  const view = page();
  await view.onShow();
  return { view, sent, dialogs };
}

test('饮食偏好按服务端结果勾选，保留输入草稿，一次请求完成增删，重新开聊再次读取', async t => {
  const { view, sent, dialogs } = await preferencePage(t, (body, count) => {
    if (count === 2) return { text: '偏好已更新。' };
    if (count === 3) return { text: '已保存：偏好清淡、不吃辣。' };
  });
  view.edit({ detail: { value: '尚未发送' } });
  await view.openPreferences();
  assert.equal(view.data.draft, '尚未发送');
  assert.equal(view.data.canSend, true);
  assert.equal(sent[0].text, '我的偏好');
  assert.equal(view.data.preferenceEditor.selection, '不吃香菜、偏好清淡');
  await view.savePreferences(); // 未编辑
  view.togglePreference(tap({ label: '任意文字' }));
  view.togglePreference(tap({ label: '不吃香菜' }));
  view.togglePreference(tap({ label: '不吃辣' }));
  await view.savePreferences();
  assert.equal(view.data.draft, '尚未发送');
  assert.equal(view.data.preferenceEditor, null);
  assert.deepEqual(sent.map(item => item.text), ['我的偏好', '将我的偏好改为偏好清淡、不吃辣']);
  assert.equal(sent[1].conversationId, 'thread-1');
  view.newConversation();
  dialogs.shift().success({ confirm: false });
  assert.equal(view.data.turns.length, 4);
  view.newConversation();
  dialogs.shift().success({ confirm: true });
  assert.deepEqual(view.data.turns, []);
  assert.equal(view.session.conversationId, '');
  await view.openPreferences();
  assert.equal(sent[2].conversationId, undefined);
  assert.equal(view.data.preferenceEditor.selection, '偏好清淡、不吃辣');
  assert.equal(view.session.conversationId, 'thread-3');
});

test('偏好从空开始，清空需本人确认，当前选项取消全选不能绕过确认', async t => {
  const { view, sent, dialogs } = await preferencePage(t, (body, count) => {
    if (count === 1) return { text: '还没有保存饮食偏好。' };
    if (count === 2) return { text: '已更新。' };
    if (count === 3) return { text: '已保存：偏好素食。' };
    return { text: '已清空你的饮食偏好。' };
  });
  await view.openPreferences();
  assert.equal(view.data.preferenceEditor.selection, '');
  view.clearPreferences();
  assert.equal(dialogs.length, 0);
  view.togglePreference(tap({ label: '偏好素食' }));
  await view.savePreferences();
  assert.equal(sent[1].text, '将我的偏好改为偏好素食');
  await view.openPreferences();
  view.togglePreference(tap({ label: '偏好素食' }));
  await view.savePreferences();
  view.clearPreferences();
  await dialogs.shift().success({ confirm: false });
  assert.equal(sent.length, 3);
  view.clearPreferences();
  await dialogs.shift().success({ confirm: true });
  assert.equal(sent[3].text, '清空我的偏好');
  assert.equal(view.data.preferenceEditor, null);
});

test('偏好请求丢包后原键重试，发送中禁止清空、重开和重复保存', async t => {
  let reject;
  const { view, sent, dialogs } = await preferencePage(t, (body, count) => {
    if (count === 2) return new Promise((_, fail) => { reject = fail; });
    if (count === 3) return { text: '这是已处理的请求，偏好没有再次更改。' };
  });
  await view.openPreferences();
  view.togglePreference(tap({ label: '不吃辣' }));
  const waiting = view.savePreferences();
  view.newConversation();
  view.clearPreferences();
  await view.openPreferences();
  await view.savePreferences();
  assert.equal(dialogs.length, 0);
  assert.equal(sent.length, 2);
  reject(new Error('断线'));
  await waiting;
  assert.equal(view.data.canRetry, true);
  assert.equal(view.data.preferenceEditor, null);
  await view.retry();
  assert.deepEqual(sent[1], sent[2]);
  assert.match(view.data.turns.at(-1).text, /没有再次更改/);
});

test('切号后的清空确认失效，旧偏好和对话不会带给新账号', async t => {
  let version = 1;
  t.mock.method(java, 'sessionVersion', () => version);
  const { view, sent, dialogs } = await preferencePage(t);
  await view.openPreferences();
  view.clearPreferences();
  version++;
  await dialogs.shift().success({ confirm: true });
  assert.equal(sent.length, 1);
  await view.onShow();
  assert.equal(view.data.preferenceEditor, null);
  assert.deepEqual(view.data.turns, []);
  await view.openPreferences();
  view.togglePreference(tap({ label: '不吃辣' }));
  version++;
  await view.savePreferences();
  assert.equal(sent.length, 2);
  assert.equal(view.data.preferenceEditor, null);
  assert.equal(view.data.realStatus, 'error');
  assert.match(view.data.accessError, /刷新/);
});

test('未识别或非偏好回答不展示可写选项，未明的订单确认结果不会被新对话丢弃', async t => {
  const { view, dialogs } = await preferencePage(t, (body, count) => {
    if (count === 1) return { text: '已保存：不吃辣、未知选项。' };
    if (count === 2) return { kind: 'fallback', text: '已保存：不吃辣。' };
  });
  await view.openPreferences();
  assert.equal(view.data.preferenceEditor, null);
  await view.openPreferences();
  assert.equal(view.data.preferenceEditor, null);
  await view.send('查看规则');
  assert.equal(view.data.preferenceEditor, null);
  view.data.turns.push({ recovery: '请先回查确认结果' });
  view.newConversation();
  assert.equal(dialogs.length, 0);
});
