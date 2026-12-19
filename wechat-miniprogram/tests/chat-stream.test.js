const test = require('node:test');
const assert = require('node:assert/strict');
const java = require('../miniprogram/java-client');
const tick = () => new Promise(resolve => setImmediate(resolve));
const bytes = text => Uint8Array.from(Buffer.from(text)).buffer;
const line = event => JSON.stringify(event) + '\r\n';

async function host(t) {
  java.reset();
  const tasks = [], legacy = [], routes = [];
  global.wx = {
    getAccountInfoSync: () => ({miniProgram:{envVersion:'develop'}}), getDeviceInfo: () => ({platform:'devtools'}),
    canIUse: key => key === 'request.object.enableChunked',
    reLaunch: ({url}) => routes.push(url),
    request(options) {
      const task = {
        options, aborted:false,
        abort() { this.aborted = true; options.fail({errMsg:'abort'}); },
        onChunkReceived(fn) { this.receive = fn; },
        push(data) { this.receive({data:typeof data === 'string' ? bytes(data) : data}); },
        end(statusCode=200,data='',header={}) { options.success({statusCode,data,header}); },
        done(text,extra={}) {
          this.push(line({type:'done',reply:{messageId:options.data.messageId,conversationId:'chat',kind:'text',text,...extra}}));
          this.end();
        }
      };
      tasks.push(task);
      return task;
    }
  };
  java.setTransport(async q=>{
    if(q.path.endsWith('/dev/sessions'))return {body:{accessToken:'mock'}};
    if(q.path.endsWith('/me'))return {body:{status:'approved',allowedActions:['chat.send','drafts.create']}};
    if(q.path.endsWith('/logout'))return {status:204};
    if(q.path.endsWith('/chat/messages')) {
      legacy.push(q);
      return {body:{...q.data,kind:'text',text:'旧版回复'}};
    }
    throw Error(q.path);
  });
  t.after(()=>{java.reset();delete global.wx;delete global.Page;});
  await java.loginDev();
  let definition;
  global.Page = d => { definition = d; };
  const path=require.resolve('../miniprogram/pages/chat/index');
  delete require.cache[path]; require(path);
  const page={...definition,data:structuredClone(definition.data),setData(p,done){Object.assign(this.data,p);done?.();}};
  page.onLoad({});
  await page.onShow();
  return {page,tasks,legacy,routes};
}

test('流式 429 使用响应头倒计时，等待时拦截快捷按钮、连点和键盘确认，保留草稿和原问题编号', async t => {
  const {page,tasks,legacy}=await host(t);
  t.mock.timers.enable({apis:['Date','setTimeout'],now:100000});
  page.edit({detail:{value:'今晚有什么饭'}});
  const first=page.send(); await tick();
  tasks[0].end(429,bytes('{"code":"RATE_LIMITED"}'),{'retry-after':'5'});
  await first;
  assert.equal(page.data.retrySeconds,5);
  assert.equal(page.data.draft,'今晚有什么饭');
  assert.equal(page.data.canRetry,true);
  const original=tasks[0].options.data;
  t.mock.timers.tick(1000);
  assert.equal(page.data.retrySeconds,4);
  await page.retry();
  await page.send('社区规则');
  await page.openPreferences();
  await page.send({type:'confirm',detail:{value:'新问题还在写'}});
  assert.equal(page.data.draft,'新问题还在写');
  t.mock.timers.tick(3999);
  assert.equal(page.data.retrySeconds,1);
  await page.retry();
  assert.equal(page.session.pending.messageId,original.messageId);
  t.mock.timers.tick(1);
  await tick();
  assert.equal(page.data.retrySeconds,0);
  assert.equal(tasks.length,1);
  const retry=page.retry(); await page.retry(); await tick();
  assert.equal(tasks.length,2);
  assert.deepEqual(tasks[1].options.data,original);
  tasks[1].done('晚饭菜单');
  await retry;
  assert.deepEqual(page.data.turns.map(turn=>turn.text),['今晚有什么饭','晚饭菜单']);
  assert.equal(page.data.draft,'新问题还在写');
  assert.equal(page.data.canRetry,false);
  assert.equal(legacy.length,0);
});

test('429 离开页面暂停计时，返回按绝对时间恢复，到期和切号都不重发',async t=>{
  const {page,tasks}=await host(t);
  t.mock.timers.enable({apis:['Date','setTimeout'],now:100000});
  const waiting=page.send('查菜单'); await tick();
  tasks[0].end(429,'',{'Retry-After':'60'});
  await waiting;
  page.onHide();
  t.mock.timers.tick(56050);
  assert.equal(page.data.retrySeconds,60);
  await page.onShow();
  assert.equal(page.data.retrySeconds,4);
  t.mock.timers.tick(950);
  assert.equal(page.data.retrySeconds,3);
  page.onHide();
  t.mock.timers.tick(3000);
  await page.onShow();
  assert.equal(page.data.retrySeconds,0);
  assert.equal(tasks.length,1);
  const retry=page.retry(); await tick();
  tasks[1].end(429,'',{'Retry-After':'30'});
  await retry;
  assert.equal(page.data.retrySeconds,30);
  page.onHide(); await java.logout(); await java.loginDev(); await page.onShow();
  assert.equal(page.data.retrySeconds,0);
  assert.equal(page.data.canRetry,false);
  assert.deepEqual(page.data.turns,[]);
  assert.equal(page.session.pending,null);
  const next=page.send('新住户'); await tick();
  assert.notEqual(tasks[2].options.data.messageId,tasks[1].options.data.messageId);
  tasks[2].done('你好'); await next;
  page.onUnload();
  t.mock.timers.tick(60000);
  assert.equal(tasks.length,3);
});

test('普通 HTTP 的 Retry-After 同样生效，重新开聊不能绕过，缺失秒数不伪造等待时间',async t=>{
  const {page,tasks}=await host(t);
  t.mock.timers.enable({apis:['Date','setTimeout'],now:100000});
  delete wx.canIUse;
  java.setTransport(null);
  const first=page.send('菜单'); await tick();
  tasks[0].end(429,{code:'RATE_LIMITED'},{'RETRY-AFTER':'3'});
  await first;
  assert.equal(page.data.retrySeconds,3);
  page.clearThread();
  await page.send('新话题');
  assert.equal(tasks.length,1);
  t.mock.timers.tick(3000);
  assert.equal(page.data.retrySeconds,0);
  const next=page.send('新话题'); await tick();
  tasks[1].end(429,{code:'RATE_LIMITED'});
  await next;
  assert.equal(page.data.retrySeconds,0);
  assert.match(page.data.messageError,/稍后/);
  assert.equal(page.data.canRetry,true);
});

test('真实请求逐字节接收中文、表情和多行，向上阅读时不抢滚动，最终完整回复替换临时气泡',async t=>{
  const {page,tasks,legacy}=await host(t);
  const pending=page.send('昨天有什么饭'); await tick();
  const task=tasks[0];
  assert.ok(task);
  assert.match(task.options.url,/\/api\/v1\/chat\/messages\/stream$/);
  assert.equal(task.options.method,'POST');
  assert.equal(task.options.enableChunked,true);
  assert.equal(task.options.header.Authorization,'Bearer mock');
  task.push(line({type:'start'})+line({type:'status',text:'查菜单'}));
  assert.equal(page.data.streamStatus,'查菜单');
  const before=page.data.anchor;
  page.touchThread();
  const data=Buffer.from(line({type:'delta',text:'午餐🍚\n'}));
  for(const b of data) task.push(Uint8Array.of(b).buffer);
  assert.equal(page.data.streamText,'午餐🍚\n');
  task.push(line({type:'delta',text:'晚餐'})+line({type:'delta',text:'🍜'}));
  await new Promise(done=>setTimeout(done,110));
  assert.equal(page.data.streamText,'午餐🍚\n晚餐🍜');
  assert.equal(page.data.anchor,before);
  assert.equal(page.data.unseen,true);
  assert.equal(page.data.turns.length,1);
  page.jumpLatest();
  task.done('仅供回顾\n午餐🍚\n晚餐🍜');
  await pending;
  assert.equal(page.data.turns.length,2);
  assert.equal(page.data.turns[1].text,'仅供回顾\n午餐🍚\n晚餐🍜');
  assert.deepEqual(page.data.turns[1].offers,[]);
  assert.equal(page.data.streamText,'');
  assert.equal(page.data.sending,false);
  assert.equal(legacy.length,0);
});

for(const fault of ['error','broken','disconnect','missing','wrongId']) {
  test('流中断 '+fault+' 不自动重发，原编号重试只出现一张待确认草稿',async t=>{
    const {page,tasks,legacy}=await host(t);
    page.edit({detail:{value:'订一份晚餐'}});
    const sending=page.send(); await tick();
    const task=tasks[0];
    task.push(line({type:'start'})+line({type:'delta',text:'正在核对'}));
    if(fault==='disconnect')task.options.fail({errMsg:'timeout'});
    else if(fault==='wrongId')task.done('错误',{messageId:'other'});
    else {
      if(fault==='error')task.push(line({type:'error',code:'AGENT',message:'请稍后再试'}));
      if(fault==='broken')task.push('{"type":"delta","text":"半行');
      task.end();
    }
    await sending;
    assert.equal(page.data.canRetry,true);
    if(fault==='error')assert.match(page.data.error,/请稍后再试/);
    assert.equal(page.data.streamText,'');
    assert.equal(page.data.turns.length,1);
    assert.equal(page.data.draft,'订一份晚餐');
    assert.equal(tasks.length,1);
    page.edit({detail:{value:'另一个问题'}});
    const retry=page.retry();await page.retry();await tick();
    assert.equal(tasks.length,2);
    assert.deepEqual(tasks[1].options.data,task.options.data);
    task.done('迟到的回复');
    tasks[1].done('请核对',{kind:'draft',draft:{draftId:'d1',slot:'dinner',qty:1,totalFen:1000}});
    await retry;
    assert.equal(page.data.draft,'另一个问题');
    assert.deepEqual(page.data.turns.map(x=>x.role),['user','assistant']);
    assert.equal(page.data.turns[1].draft.draftId,'d1');
    assert.equal(page.session.pending,null);
    assert.equal(legacy.length,0);
  });
}

async function checkDismissal(t, question, result = {}) {
  const {page,tasks} = await host(t);
  const draftId = '00000000-0000-4000-8000-000000000601';
  const other = '00000000-0000-4000-8000-000000000602';
  for (const id of [draftId, other]) {
    const pending = page.send('订一份晚餐'); await tick();
    tasks.at(-1).done('请确认', {kind:'draft',draft:{draftId:id,source:'agent',qty:1,slot:'dinner',totalFen:1800}});
    await pending;
  }
  const turn = page.data.turns[1];
  const protectedTurns = [
    page.data.turns[3],
    {...turn, draft:{...turn.draft,source:'manual'}},
    {...turn, recovery:'请先核对确认结果'},
    {...turn, order:{status:'SUBMITTED',draftId}},
    {...turn, conversationId:'elsewhere'}
  ];
  page.setData({turns:page.data.turns.slice(0,3).concat(structuredClone(protectedTurns))});
  const confirm = t.mock.method(java,'confirmDraft',async()=>({}));
  const lookup = t.mock.method(java,'listOrders',async()=>({items:[]}));
  const tap = {currentTarget:{dataset:{index:1,draftId}}};
  const pending = page.send(question); await tick();
  const task = tasks.at(-1);
  task.push(line({type:'delta',text:'已放弃'}));
  await page.submitOrder(tap);
  await page.lookupOrder(tap);
  page.dropDraft(tap);
  assert.equal(page.data.turns[1].draft.draftId,draftId);
  task.done('已放弃这份草稿。',{...result,dismissedDraftId:draftId});
  await pending;
  assert.equal(page.data.turns[1].draft,null);
  assert.match(page.data.turns[1].text,/已放弃/);
  assert.deepEqual(page.data.turns.slice(3,8),protectedTurns);
  await page.submitOrder(tap);
  assert.equal(confirm.mock.callCount(),0);
  assert.equal(lookup.mock.callCount(),0);
  return page;
}

test('仅正式放弃回执收起本会话指定助手草稿，发送过程中不能确认、回查或手动放弃', async t => {
  await checkDismissal(t,'这份不要了');
});

test('放弃这份再看菜单，收起指定助手草稿，新菜单仍可选餐', async t => {
  const offer = { offerId:'meal-1', title:'番茄牛腩饭', slots:['dinner'], remainingQty:2, unitPriceFen:1800 };
  const page = await checkDismissal(t,'这份先不订了，看看晚餐菜单',{kind:'offers',offers:[offer]});
  const index = page.data.turns.length - 1;
  assert.equal(page.data.turns[index].offers[0].offerId,offer.offerId);
  page.startBooking({currentTarget:{dataset:{index,id:offer.offerId}}});
  assert.equal(page.data.booking.id,offer.offerId);
});

test('放弃这份再查我的订单，收起指定助手草稿并保留查询到的已提交订单', async t => {
  const order = { orderId:'order-1', draftId:'another-draft', title:'时蔬饭', status:'SUBMITTED', qty:1, slot:'lunch' };
  const page = await checkDismissal(t,'放弃这份草稿，查我的订单',{kind:'orders',orders:[order]});
  const receipt = page.data.turns.at(-1).orders[0];
  assert.equal(receipt.orderId,order.orderId);
  assert.equal(receipt.statusLabel,'已提交');
});

test('仅有放弃文字、未知编号、未授权的回复类型和错误格式均不触发放弃，按钮仍能手动收起', async t => {
  const {page,tasks} = await host(t);
  const draftId = '00000000-0000-4000-8000-000000000603';
  const pending = page.send('订一份'); await tick();
  tasks[0].done('请确认',{kind:'draft',draft:{draftId,source:'agent'}});
  await pending;
  for (const fields of [{}, {dismissedDraftId:'demo-3'}, {dismissedDraftId:[draftId]},
      {kind:'offers',offers:[]}, {kind:'orders',orders:[]},
      {kind:'orders',orders:[],dismissedDraftId:'demo-3'}, {kind:'offers',offers:[],dismissedDraftId:[draftId]},
      {kind:'draft',dismissedDraftId:draftId}, {kind:'sources',dismissedDraftId:draftId}, {kind:'clarify',dismissedDraftId:draftId},
      {dismissedDraftId:'00000000-0000-4000-8000-000000000604'}, {kind:'fallback',dismissedDraftId:draftId}]) {
    const sending = page.send('算了'); await tick();
    tasks.at(-1).done('已放弃',fields);
    await sending;
    assert.equal(page.data.turns[1].draft.draftId,draftId);
  }
  page.dropDraft({currentTarget:{dataset:{index:1,draftId}}});
  assert.equal(page.data.turns[1].draft,null);
  assert.match(page.data.turns[1].text,/已放弃/);
});

test('确认开始后不能再发送放弃消息，确认未收到结果时保留回查卡和原确认键', async t => {
  const {page,tasks} = await host(t);
  const draftId = '00000000-0000-4000-8000-000000000605';
  const pending = page.send('订一份'); await tick();
  tasks[0].done('请确认',{kind:'draft',draft:{draftId,source:'agent'}});
  await pending;
  let fail;
  t.mock.method(java,'confirmDraft',()=>new Promise((_,reject)=>{fail=reject;}));
  const confirming = page.submitOrder({currentTarget:{dataset:{index:1,draftId}}});
  const key = page.confirmKeys[draftId];
  assert.ok(key);
  await page.send('算了');
  assert.equal(tasks.length,1);
  fail(Error('结果待核对'));
  await confirming;
  const after = page.send('算了'); await tick();
  tasks[1].done('已放弃',{dismissedDraftId:draftId});
  await after;
  assert.equal(page.data.turns[1].draft.draftId,draftId);
  assert.equal(page.data.turns[1].recovery,'结果待核对');
  assert.equal(page.confirmKeys[draftId],key);
});

test('无分块能力走原接口，旧路由未上线时仅在流开始前兼容，沿用同一编号',async t=>{
  const {page,tasks,legacy}=await host(t);
  const canIUse=wx.canIUse;
  delete wx.canIUse;
  await page.send('旧系统');
  assert.equal(tasks.length,0);
  assert.equal(page.data.turns.at(-1).text,'旧版回复');
  wx.canIUse=canIUse;
  const second=page.send('旧服务');await tick();
  tasks[0].end(404);
  await second;
  assert.equal(legacy.length,2);
  assert.deepEqual(legacy[1].data,tasks[0].options.data);
  const third=page.send('流已开始');await tick();
  tasks[1].push(line({type:'start'}));
  tasks[1].end(404);
  await third;
  assert.equal(legacy.length,2);
  assert.equal(page.data.canRetry,true);
});

for(const cause of ['unload','account','401','403']) {
  test('停止流并隔离迟到内容 '+cause,async t=>{
    const {page,tasks,legacy,routes}=await host(t);
    const pending=page.send('私密问题');await tick();
    const task=tasks[0];
    task.push(line({type:'delta',text:'旧住户'})+line({type:'delta',text:'的私人回复'}));
    if(cause==='unload')page.onUnload();
    else if(cause==='account'){await java.logout();await java.loginDev();}
    else task.end(Number(cause));
    if(cause==='unload'||cause==='account')assert.equal(task.aborted,true);
    task.done('迟到的回答');
    await pending;
    assert.ok(!JSON.stringify(page.data).includes('迟到的回答'));
    if(cause!=='unload'){
      assert.equal(page.data.streamText,'');
      assert.deepEqual(page.data.turns,[]);
    }
    if(cause==='401')assert.ok(routes.some(url=>url.includes('login')));
    assert.equal(legacy.length,0);
  });
}

test('同一包包含多条短语与 done，逐段呈现真实片段，完整卡片最后出现',async t=>{
  const {page,tasks}=await host(t);
  const paints=[];
  const update=page.setData.bind(page);
  page.setData=patch=>{
    if(patch.streamText)paints.push(patch.streamText);
    update(patch);
  };
  const pending=page.send('今天有什么饭');await tick();
  const task=tasks[0];
  const reply={kind:'offers',messageId:task.options.data.messageId,text:'最终菜单',offers:[{offerId:'meal',slots:['lunch']}]};
  task.push(['今天','有','牛腩饭'].map(text=>line({type:'delta',text})).join('')+line({type:'done',reply}));
  task.end();
  await tick();
  assert.deepEqual(paints,['今天']);
  assert.equal(page.data.sending,true);
  assert.equal(page.data.turns.length,1);
  await pending;
  assert.deepEqual(paints,['今天','今天有','今天有牛腩饭']);
  assert.equal(page.data.turns[1].text,'最终菜单');
  assert.equal(page.data.turns[1].offers.length,1);
  assert.equal(page.data.streamText,'');
  assert.equal(page.stream,null);
});

test('大量同包片段加速结束，等待绘制时卸载会释放计时器与发送锁等待',async t=>{
  const {page,tasks}=await host(t);
  for(const unload of [false,true]){
    const pending=page.send('查菜单');await tick();
    const task=tasks.at(-1),stream=page.stream;
    const updates=[];
    t.mock.method(page,'received',patch=>updates.push(patch.streamText));
    task.push(line({type:'delta',text:'饭'}).repeat(300));
    task.done('完成');
    await tick();
    if(unload)page.onUnload();
    await pending;
    assert.equal(page.stream,null);
    if(unload){
      assert.deepEqual(updates,['饭']);
      assert.equal(stream.cancelled,true);
    } else {
      assert.ok(updates.length<=13);
      assert.equal(updates.at(-2),'饭'.repeat(300));
    }
  }
});

test('无 TextDecoder 的宿主能按字节读取中文表情，兼容无末尾换行及只给完整响应的宿主',async t=>{
  const {page,tasks}=await host(t);
  const decoder=global.TextDecoder;
  global.TextDecoder=undefined;
  t.after(()=>{global.TextDecoder=decoder;});
  for (const buffered of [false,true]) {
    const pending=page.send('看规则');await tick();
    const task=tasks.at(-1);
    const reply={messageId:task.options.data.messageId,kind:'sources',text:'取餐🐱',citations:[{title:'规则'}]};
    const payload=line({type:'delta',text:'原文🐱'})+JSON.stringify({type:'done',reply});
    if(!buffered)for(const byte of Buffer.from(payload))task.push(Uint8Array.of(byte).buffer);
    assert.equal(page.data.streamText,buffered?'':'原文🐱');
    task.end(200,bytes(payload));
    await pending;
    assert.equal(page.data.turns.at(-1).text,'取餐🐱');
    assert.equal(page.data.turns.at(-1).citations.length,1);
  }
});

test('切后台时中断的流可用原编号恢复，已收到完整结果的流直接显示，无需重发',async t=>{
  const {page,tasks}=await host(t);
  page.edit({detail:{value:'今晚吃什么'}});
  const waiting=page.send(); await tick();
  tasks[0].push(line({type:'delta',text:'部分回复'}));
  page.onHide();
  await waiting;
  assert.equal(tasks[0].aborted,true);
  assert.equal(page.data.streamText,'');
  assert.equal(page.data.draft,'今晚吃什么');
  await page.onShow();
  const again=page.retry(); await tick();
  assert.deepEqual(tasks[1].options.data,tasks[0].options.data);
  tasks[1].push(line({type:'delta',text:'待绘制'}).repeat(10));
  tasks[1].done('完整回复');
  await tick();
  page.onHide();
  await again;
  await page.onShow();
  assert.equal(page.stream,null);
  assert.deepEqual(page.data.turns.map(turn=>turn.text),['今晚吃什么','完整回复']);
  assert.equal(page.data.canRetry,false);
  assert.equal(tasks.length,2);
});

test('只有 done 的回复直接展示，不用最终答案模拟片段',async t=>{
  const {page,tasks}=await host(t);
  const paints=t.mock.method(page,'received');
  const pending=page.send('你好');await tick();
  tasks[0].done('完整答案');
  await pending;
  assert.equal(paints.mock.callCount(),1);
  assert.equal(page.data.turns[1].text,'完整答案');
});

test('收到 done 后队列仍在刷新时切换账号，旧卡片不能出现在新会话',async t=>{
  const {page,tasks}=await host(t);
  const pending=page.send('看订单');await tick();
  tasks[0].push(line({type:'delta',text:'旧住户'}).repeat(10));
  tasks[0].done('旧订单',{kind:'orders',orders:[{orderId:'private'}]});
  await tick();
  await java.logout();await java.loginDev();
  await pending;
  assert.equal(page.data.streamText,'');
  assert.deepEqual(page.data.turns,[]);
  assert.equal(page.stream,null);
});
