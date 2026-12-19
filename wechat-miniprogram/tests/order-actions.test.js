const test = require('node:test');
const assert = require('node:assert/strict');
const java = require('../miniprogram/java-client');

const tap = dataset => ({currentTarget:{dataset}});
const tick = () => new Promise(resolve => setImmediate(resolve));
const order = {orderId:'order-0123456789', title:'番茄牛腩饭', qty:2, unitPriceFen:1685, totalFen:3370,
  serviceDate:'2099-12-15', slot:'dinner', pickupNote:'中心花园长廊', status:'SUBMITTED', version:1,
  createdAt:'2026-12-14T17:24:10Z', cutoffAt:'2099-12-15T16:30:00+08:00',
  history:[{status:'SUBMITTED',at:'2026-12-14T17:24:10Z',actorKind:'buyer'}]};
const event = tap({id:order.orderId});
const path = '/api/v1/orders/' + order.orderId;
const failure = (status,code) => Object.assign(Error('请求失败'),{status,code});
function ended(status,actorKind) {
  return {...order,status,version:2,history:order.history.concat({status,actorKind,at:'2026-12-15T15:30:00+08:00'})};
}
async function setup(t, side='buyer') {
  let view;
  const fx = {detail:order, requests:[], modals:[], confirm:true, write:()=>assert.fail('不应写入')};
  java.reset();
  global.wx={getDeviceInfo:()=>({platform:'devtools'}),login:o=>o.success({code:'temp'}),reLaunch:()=>{},
    showModal:o=>{fx.modals.push(o);if(fx.confirm!=null)o.success({confirm:fx.confirm});}};
  global.Page=def=>{
    view={...def,data:structuredClone(def.data),setData(patch) {
      for(const [k,v] of Object.entries(patch)){
        const m=/^items\[(\d+)\]$/.exec(k);
        if(m)this.data.items[Number(m[1])]=v;
        else this.data[k]=v;
      }
    }};
  };
  const file=require.resolve('../miniprogram/pages/orders/index');
  delete require.cache[file];require(file);
  java.setTransport(async req=>{
    if(req.path.endsWith('/auth/wechat'))return {body:{accessToken:'test'}};
    if(req.path.endsWith('/auth/logout'))return {status:204};
    if(req.path==='/api/v1/me')return {body:{status:'approved',allowedActions:[]}};
    if(['/api/v1/orders','/api/v1/seller/orders'].includes(req.path))
      return {body:{items:[{...order,history:undefined}],nextCursor:'more'}};
    fx.requests.push(req);
    if(req.method==='POST')return {body:await fx.write(req)};
    assert.equal(req.path,path);
    return {body:fx.read ? await fx.read() : fx.detail};
  });
  t.after(()=>{java.reset();delete global.wx;delete global.Page;});
  await java.loginWechat();
  if(side==='buyer')await view.onShow();
  else await view.switchSide(tap({side}));
  await view.toggleDetail(event);
  fx.view=view;
  return fx;
}

test('详情按北京时间跨日展示时间和历史，按分显示金额，收起后不保留详情',async t=>{
  const {view}=await setup(t);
  const d=view.data.detail;
  assert.equal(d.createdLabel,'2026-12-15 01:24');
  assert.equal(d.cutoffLabel,'2099-12-15 16:30');
  assert.equal(d.steps[0].actor,'买家');
  assert.equal(d.priceLine,'16.85 元 × 2');
  assert.equal(d.totalLine,'合计 33.70 元');
  assert.equal(d.action,'cancel');
  await view.toggleDetail(event);
  assert.equal(view.data.detail,null);
});
for(const side of ['buyer','seller']){
  test(side+' 专属操作，二次确认防连点，结束后同步列表并收起按钮',async t=>{
    const fx=await setup(t,side), view=fx.view;
    const action=side==='buyer'?'cancel':'complete';
    const status=side==='buyer'?'CANCELLED':'COMPLETED';
    assert.equal(view.data.detail.action,action);
    fx.confirm=false;
    await view.confirmAction(event);
    assert.equal(fx.requests.length,1);
    fx.confirm=null;
    const pending=view.confirmAction(event);
    await view.confirmAction(event);
    assert.equal(fx.modals.length,2);
    assert.match(fx.modals[1].content,/2099-12-15.*晚餐/);
    assert.match(fx.modals[1].content,/33.70/);
    if(side==='seller') assert.match(fx.modals[1].content,/尚未到|未到供应|提前/);
    fx.write=()=>{fx.detail=ended(status,side);return {...fx.detail,history:undefined};};
    fx.modals[1].success({confirm:true});
    await pending;
    const writes=fx.requests.filter(r=>r.method==='POST');
    assert.equal(writes.length,1);
    assert.equal(writes[0].path,path+'/'+action);
    assert.ok(writes[0].header['Idempotency-Key']);
    assert.equal(writes[0].data,undefined);
    assert.equal(view.data.items[0].status,status);
    assert.equal(view.data.next,'more');
    assert.equal(view.data.detail.steps.length,2);
    assert.equal(view.data.detail.action,'');
    await view.confirmAction(event);
    assert.equal(fx.modals.length,2);
  });
}
test('响应丢失且回查断网，只允许重新查单，仍为已提交时再次确认复用原键',async t=>{
  const fx=await setup(t), view=fx.view;
  fx.write=()=>{throw failure(503);};
  fx.read=()=>{throw failure(503);};
  await view.confirmAction(event);
  assert.match(view.data.detailError,/查|确认/);
  await view.confirmAction(event);
  assert.equal(fx.modals.length,1);
  fx.read=null;
  await view.refreshDetail(event);
  assert.equal(fx.requests.filter(r=>r.method==='POST').length,1);
  fx.write=()=>{fx.detail=ended('CANCELLED','buyer');throw failure(0,'NETWORK');};
  await view.confirmAction(event);
  const writes=fx.requests.filter(r=>r.method==='POST');
  assert.equal(writes.length,2);
  assert.equal(writes[0].header['Idempotency-Key'],writes[1].header['Idempotency-Key']);
  assert.equal(view.data.items[0].status,'CANCELLED');
  assert.equal(view.data.detail.action,'');
});
test('竞争终态以查回结果为准，保留管理员登记记录',async t=>{
  const fx=await setup(t);
  fx.write=()=>{fx.detail=ended('COMPLETED','admin');throw failure(409,'ALREADY_FINAL');};
  await fx.view.confirmAction(event);
  assert.equal(fx.view.data.detail.steps[1].actor,'管理员');
  assert.equal(fx.view.data.items[0].status,'COMPLETED');
  assert.equal(fx.view.data.detail.action,'');
  assert.doesNotMatch(fx.view.data.detailNote,/取消成功/);
});
for (const status of [401,403,404,410]) {
  test('写入或回查失去访问权限 '+status+' 后清空单号、列表、详情',async t=>{
    const fx=await setup(t), view=fx.view;
    view.setData({visibleOrderNumber:order.orderId});
    fx.write=()=>{throw failure(status===403?503:status);};
    fx.read=()=>{throw failure(status);};
    await view.confirmAction(event);
    assert.deepEqual(view.data.items,[]);
    assert.equal(view.data.detail,null);
    assert.equal(view.data.next,'');
    assert.equal(view.data.visibleOrderNumber,'');
    assert.ok(!JSON.stringify(view.data).includes(order.orderId));
  });
}
test('确认框打开期间换号，旧确认不发请求也不带出内容',async t=>{
  const fx=await setup(t);
  fx.confirm=null;
  const pending=fx.view.confirmAction(event);
  await java.logout();await java.loginWechat();
  fx.modals[0].success({confirm:true});
  await pending;
  assert.equal(fx.requests.length,1);
  assert.deepEqual(fx.view.data.items,[]);
  assert.equal(fx.view.data.detail,null);
});
test('取消正在写入时下拉与切栏不会丢失最终状态或重复取消', async t => {
  const fx = await setup(t), {view} = fx;
  let finish, stopped = 0;
  wx.stopPullDownRefresh = () => stopped++;
  fx.write = () => new Promise(done => { finish = done; });
  const pending = view.confirmAction(event);
  await tick();
  await view.onPullDownRefresh();
  await view.switchSide(tap({side:'seller'}));
  await view.switchSide(tap({side:'buyer'}));
  await view.confirmAction(event);
  fx.detail = ended('CANCELLED','buyer');
  finish(fx.detail);
  await pending;
  assert.equal(stopped, 1);
  assert.equal(fx.requests.filter(req => req.method === 'POST').length, 1);
  assert.equal(view.data.items[0].status, 'CANCELLED');
  assert.equal(view.data.detail.action, '');
  assert.equal(view.data.saving, false);
  await view.switchSide(tap({side:'seller'}));
  assert.equal(view.data.side, 'seller');
});

test('切栏后迟到的详情失败、离开后的写回都不能恢复旧内容',async t=>{
  const fx=await setup(t), view=fx.view;
  let reject,release;
  fx.read=()=>new Promise((_,fail)=>{reject=fail;});
  const old=view.refreshDetail(event);await tick();
  await view.switchSide(tap({side:'seller'}));
  reject(failure(403));await old;
  assert.equal(view.data.items.length,1);
  assert.equal(view.data.detail,null);
  fx.read=null;
  await view.toggleDetail(event);
  fx.write=()=>new Promise(done=>{release=done;});
  const write=view.confirmAction(event);await tick();
  view.onHide();
  release(ended('COMPLETED','seller'));await write;
  assert.deepEqual(view.data.items,[]);
  assert.equal(view.data.detail,null);
});

test('写入成功后，滞后或断网的详情不能让已结束的订单再次出现操作',async t=>{
  const fx=await setup(t), view=fx.view;
  fx.write=()=>ended('CANCELLED','buyer');
  await view.confirmAction(event);
  assert.equal(view.data.items[0].status,'CANCELLED');
  assert.equal(view.data.detail,null);
  assert.match(view.data.detailError,/已更新/);
  fx.read=()=>{throw failure(503);};
  await view.refreshDetail(event);
  assert.equal(view.data.items[0].status,'CANCELLED');
  await view.confirmAction(event);
  assert.equal(fx.modals.length,1);
  fx.read=()=>ended('CANCELLED','buyer');
  await view.refreshDetail(event);
  assert.equal(view.data.detail.action,'');
});
test('同一会话切栏查回时，重试只复用对应角色的幂等键',async t=>{
  const fx=await setup(t), view=fx.view;
  fx.write=()=>{throw failure(503);};
  await view.confirmAction(event);
  for (const side of ['seller','buyer']) {
    await view.switchSide(tap({side}));
    await view.toggleDetail(event);
    await view.confirmAction(event);
  }
  const keys=fx.requests.filter(q=>q.method==='POST').map(q=>q.header['Idempotency-Key']);
  assert.equal(keys.length,3);
  assert.notEqual(keys[0],keys[1]);
  assert.equal(keys[0],keys[2]);
});
test('同一列表内收起详情后，迟到的撤权仍会清空列表',async t=>{
  const fx=await setup(t), view=fx.view;
  let reject;
  fx.read=()=>new Promise((_,fail)=>{reject=fail;});
  const pending=view.refreshDetail(event);
  await tick();
  await view.toggleDetail(event);
  reject(failure(403,'MEMBER_REVOKED'));
  await pending;
  assert.equal(view.data.restricted,true);
  assert.deepEqual(view.data.items,[]);
  assert.equal(view.data.detail,null);
});
test('订单号不匹配的回复不能显示或触发操作',async t=>{
  const fx=await setup(t), view=fx.view;
  fx.read=()=>({...order,orderId:'wrong-order',title:'不应显示'});
  await view.refreshDetail(event);
  assert.equal(view.data.detail,null);
  assert.ok(!JSON.stringify(view.data).includes('不应显示'));
  await view.confirmAction(event);
  assert.equal(fx.modals.length,0);
});
