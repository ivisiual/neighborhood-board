const test = require('node:test');
const assert = require('node:assert/strict');
const java = require('../miniprogram/java-client');
const config = require('../miniprogram/config');

function page(name) {
  let instance;
  global.Page = spec => {
    instance = { ...spec, data: structuredClone(spec.data), setData(patch) {
      for (const [key, value] of Object.entries(patch)) {
        const index = /^items\[(\d+)\]$/.exec(key);
        if (index) this.data.items[Number(index[1])] = value;
        else this.data[key] = value;
      }
    } };
  };
  const path = require.resolve('../miniprogram/pages/' + name + '/index');
  delete require.cache[path];
  require(path);
  return instance;
}
function environment(t, transport) {
  const old = config.communityCode;
  let codes = 0;
  global.wx = {
    login({ success }) { success({ code: 'temporary-' + ++codes }); },
    getDeviceInfo() { return { platform: 'devtools' }; }
  };
  config.communityCode = 'D001';
  java.reset();
  java.setTransport(transport);
  t.after(() => { config.communityCode = old; java.reset(); delete global.wx; delete global.Page; });
}
test('并发微信登录只兑换一次，401 后显式重登，旧请求不会清掉新会话', async t => {
  const logins = [];
  let rejectOld;
  environment(t, async req => {
    if (req.path === '/api/v1/auth/wechat') {
      logins.push(req.data);
      return { body: { accessToken: 's' + logins.length } };
    }
    if (req.path === '/api/v1/orders') return new Promise((_, reject) => { rejectOld = reject; });
    if (req.path === '/api/v1/me') {
      if (req.header.Authorization === 'Bearer s1') throw Object.assign(new Error('过期'), { status: 401 });
      return { body: { status: 'pending' } };
    }
    assert.fail(req.path);
  });
  await Promise.all([java.loginWechat(),java.loginWechat()]);
  assert.deepEqual(await Promise.all([java.ensureSession(), java.ensureSession()]), ['s1','s1']);
  const stale = java.listOrders();
  await new Promise(done => setImmediate(done));
  await assert.rejects(java.getMe(),{status:401});
  assert.equal(logins.length,1);
  await assert.rejects(java.ensureSession(),{code:'SESSION'});
  await java.loginWechat();
  assert.equal((await java.getMe()).status, 'pending');
  rejectOld(Object.assign(new Error('过期'), { status: 401 }));
  // 查询订单不会被重新写入，旧响应无法作废刚取得的 s2。
  await stale.catch(() => {});
  assert.equal(await java.ensureSession(), 's2');
  assert.deepEqual(logins, [{ code: 'temporary-1', communityCode: 'D001' }, { code: 'temporary-2', communityCode: 'D001' }]);
});
test('住户申请、待审刷新、批准后手动建单，撤权后订单入口收起', async t => {
  let status = 'new', pendingBody, draftBody, route;
  const calls = [];
  environment(t, async req => {
    calls.push(req.path);
    if (req.path.endsWith('/auth/wechat')) return { body: { accessToken: 'resident' } };
    assert.equal(req.header.Authorization,'Bearer resident');
    if (req.path.endsWith('/me')) return { body: { status, allowedActions: status === 'approved' ? ['offers.read', 'drafts.create', 'chat.send'] : [], nickname: status === 'new' ? null : '小林' } };
    if (req.path.endsWith('/applications')) {
      pendingBody = req.data; status = 'pending'; return { body: { status } };
    }
    if (req.path.startsWith('/api/v1/offers')) return { body: { items: [
      { offerId: 'meal-7', title:'邻里晚餐', unitPriceFen:1800, remainingQty:7, slots:['dinner'],serviceDate:'2026-12-04' }
    ], nextCursor: null } };
    if (req.path.endsWith('/order-drafts')) {
      assert.ok(req.header['Idempotency-Key']); draftBody=req.data; return { body:{draftId:'draft-8'} };
    }
    assert.fail(req.path);
  });
  global.wx.navigateTo = opt => { route=opt.url; };
  await java.loginWechat();
  const entry=page('resident');
  entry.onLoad({ source:'invite' }); await entry.onShow();
  assert.equal(entry.data.status,'new');
  entry.setData({ nickname:' 小林 ',building:' ' });
  await entry.apply();
  assert.deepEqual(pendingBody,{ nickname:'小林',source:'invite' });
  assert.equal(entry.data.status,'pending');
  assert.ok(!calls.some(path=>path.includes('/offers')));
  status='approved'; await entry.refresh();
  assert.equal(entry.data.offers[0].title,'邻里晚餐');
  entry.selectOffer({ currentTarget:{dataset:{id:'meal-7'}} });
  entry.changeQty({currentTarget:{dataset:{delta:1}}});
  await entry.book();
  assert.deepEqual(draftBody,{offerId:'meal-7',slot:'dinner',qty:2});
  assert.equal(route,'/pages/chat/index?handoff=1');
  status='revoked'; await entry.onShow();
  assert.deepEqual(entry.data.offers,[]);
  assert.equal(entry.data.status,'revoked');
});
test('登录失败保留重试入口，不使用开发身份', async t => {
  const calls = [];
  environment(t, async req => { calls.push(req.path); throw Error('意外请求'); });
  global.wx.login = ({ fail }) => fail({});
  const entry = page('login'); entry.onLoad({}); await entry.onShow(); await entry.wechat();
  assert.match(entry.data.error,/微信登录/); assert.deepEqual(calls,[]);
});

const tap = dataset => ({ currentTarget: { dataset } });
const choose = value => ({ detail: { value } });
const offer = (day, id) => ({ offerId: id, title: '测试餐食', unitPriceFen: 1850, remainingQty: 12,
  serviceDate: day, slots: ['dinner'], pickupNote: '发布时的东门交接点',
  cutoffAt: day + 'T16:30:00+09:00' });

test('指定未来供应日后保留过滤条件翻页，公共点改名不改已发布餐食', async t => {
  const paths = [];
  const root = '/api/v1/offers';
  const pickup = '/api/v1/form-options/pickup';
  let actions = ['offers.read', 'drafts.create'];
  let point = '东门甲';
  environment(t, async req => {
    paths.push(req.path);
    if (req.path.endsWith('/auth/wechat')) return { body: { accessToken: 'resident' } };
    if (req.path.endsWith('/me')) return { body: { status: 'approved', allowedActions: actions } };
    if (req.path === root) return { body: { items: [offer('2026-12-04', 'today')], nextCursor: 'other' } };
    if (req.path === root + '?serviceDate=2026-12-11') return { body: { items: [offer('2026-12-11','a')], nextCursor: 'a+b' } };
    if (req.path === root + '?serviceDate=2026-12-11&cursor=a%2Bb') return { body: { items: [{ ...offer('2026-12-11','b'), cutoffAt:'2026-12-10T23:15:00Z' }], nextCursor: null } };
    if (req.path === pickup) return { body: { items: [{ code:'east', label:point }], nextCursor:'x/y' } };
    if (req.path === pickup + '?cursor=x%2Fy') return { body: { items:[{ code:'west', label:'西门' }], nextCursor:null } };
    assert.fail(req.path);
  });
  const routes = [];
  global.wx.navigateTo = ({url}) => routes.push(url);
  await java.loginWechat();
  const entry = page('resident');
  entry.onLoad({}); await entry.onShow();
  assert.equal(entry.data.canChat, false); // Existing Java versions omit chat.send.
  assert.equal(entry.data.canBook, true);
  entry.selectOffer(tap({id:'today'}));
  actions = ['offers.read', 'chat.send'];
  await entry.selectDate(choose('2026-12-11'));
  assert.equal(entry.data.selected, null);
  assert.equal(entry.data.canChat, true);
  assert.equal(entry.data.canBook, false);
  await entry.more();
  assert.deepEqual(entry.data.offers.map(item => item.offerId), ['a','b']);
  assert.deepEqual(entry.data.offers.map(item => [item.serviceDate,item.slotNames,item.remainingQty]),
    [['2026-12-11','晚餐',12],['2026-12-11','晚餐',12]]);
  assert.deepEqual(entry.data.offers.map(item => item.cutoffLabel), ['2026-12-11 15:30','2026-12-11 07:15']);
  entry.selectOffer(tap({id:'a'})); await entry.book(); assert.equal(entry.data.selected, null);
  entry.openChat(); entry.openOrders();
  assert.deepEqual(routes, ['/pages/chat/index', '/pages/orders/index']);
  await entry.pickupPoints(tap({})); await entry.pickupPoints(tap({more:'1'}));
  assert.deepEqual(entry.data.pickup.map(item => item.label), ['东门甲','西门']);
  point = '东门乙';
  await entry.pickupPoints(tap({})); await entry.pickupPoints(tap({}));
  assert.equal(entry.data.pickup[0].label,'东门乙');
  assert.equal(entry.data.offers[0].pickupNote,'发布时的东门交接点');
  actions = [];
  await entry.clearDate();
  assert.equal(entry.data.canChat, false);
  assert.equal(entry.data.canBook, false);
  assert.equal(entry.data.offers[0].offerId,'today');
  assert.equal(paths.at(-1),root);
});

test('明确打开测试住户预览后只读本机数据，预览凭据与微信身份隔离', async t => {
  const seen = [];
  const sessions = '/api/v1/dev/sessions';
  let previewCount = 0, expired = false;
  environment(t, async req => {
    seen.push([req.method, req.path, req.header.Authorization]);
    if (req.path === sessions) {
      assert.deepEqual(req.data, {persona:'approved'});
      return {body:{accessToken:'preview-' + ++previewCount}};
    }
    if (req.path.endsWith('/auth/wechat')) return {body:{accessToken:'real'}};
    assert.equal(req.header.Authorization, 'Bearer preview-' + previewCount);
    if (req.path.endsWith('/me')) return {body:{status:'approved', allowedActions:['chat.send','drafts.create']}};
    if (req.path.includes('/offers')) return {body:{items:[offer('2026-12-11','future')],nextCursor:null}};
    if (req.path.endsWith('/pickup')) {
      if (expired) throw Object.assign(new Error('会话过期'),{status:401});
      return {body:{items:[{code:'east',label:'东门'}],nextCursor:null}};
    }
    assert.fail(req.path);
  });
  global.wx.getAccountInfoSync = () => ({miniProgram:{envVersion:'develop'}});
  let route = '';
  global.wx.navigateTo = ({url}) => { route = url; };
  const gate = page('gate'); gate.onLoad({});
  assert.equal(gate.data.canPreview,true);
  assert.equal(seen.length,0);
  gate.previewResident(); assert.equal(route,'/pages/resident/index?preview=1');
  const entry = page('resident'); entry.onLoad({preview:'1'}); await entry.onShow();
  assert.equal(entry.data.preview, true);
  assert.equal(entry.data.canChat, false); assert.equal(entry.data.canBook, false);
  await entry.selectDate(choose('2026-12-11')); await entry.pickupPoints(tap({}));
  assert.equal(entry.data.pickup[0].label,'东门');
  entry.selectOffer(tap({id:'future'})); await entry.book(); await entry.apply(); entry.openChat(); entry.openOrders();
  assert.equal(entry.data.selected, null); assert.equal(route,'/pages/resident/index?preview=1');
  expired = true; await entry.pickupPoints(tap({})); await entry.pickupPoints(tap({}));
  assert.equal(entry.data.status, 'loading');
  expired = false; await entry.refresh();
  assert.equal(entry.data.status, 'approved');
  assert.equal(previewCount,2);
  assert.deepEqual(seen.filter(([method]) => method !== 'GET').map(([,path]) => path),[sessions,sessions]);
  await java.loginDev();
  assert.equal(await java.ensureSession(),'preview-3'); // Interactive and read-only clients acquired separate sessions.
  const previousMode = config.localTestResident;
  t.after(() => { config.localTestResident = previousMode; });
  config.localTestResident = false;
  await java.loginWechat();
  assert.equal(await java.ensureSession(),'real');
  assert.equal(seen.at(-1)[1],'/api/v1/auth/wechat');
});

test('真机、体验版、生产、远端地址和缺少环境信息时关闭预览，包括直接进入预览页', async t => {
  const seen = [];
  environment(t, async req => { seen.push(req.path); return {body:{accessToken:'test'}}; });
  const initialBase = config.javaBase;
  t.after(() => { config.javaBase = initialBase; });
  for (const [platform, envVersion, base] of [
    ['ios','develop','http://127.0.0.1:8080'],['devtools','trial','http://localhost'],
    ['devtools','release','http://localhost:8080'],['devtools','develop','https://neighborhood.example'],
    ['devtools','develop','http://localhost.example'],['devtools',undefined,'http://localhost']
  ]) {
    global.wx.getDeviceInfo = () => ({platform});
    global.wx.getAccountInfoSync = () => ({miniProgram:{envVersion}});
    config.javaBase = base;
    const gate = page('gate'); gate.onLoad({}); assert.equal(gate.data.canPreview,false); assert.equal(java.usingLocalTestResident(),false);
    const entry = page('resident'); entry.onLoad({preview:'1'}); await entry.onShow();
    assert.match(entry.data.error, /开发者工具/); assert.deepEqual(seen,[]);
  }
  config.javaBase='http://127.0.0.1:8080'; global.wx.getAccountInfoSync=()=>({miniProgram:{envVersion:'develop'}});
  const r = await java.openPreview();
  config.javaBase='http://localhost:8888';
  await assert.rejects(r.getMe(),/开发者工具/);
  assert.deepEqual(seen,['/api/v1/dev/sessions']);
});

test('客服和预订关闭时，住户直接查单，不发送聊天或提交首次确认', async t => {
  const seen = []; let actions = ['offers.read']; let status = 'approved';
  environment(t, async req => {
    seen.push(req.path);
    if (req.path.endsWith('/auth/wechat')) return {body:{accessToken:'member'}};
    if (req.path.endsWith('/me')) return {body:{status,allowedActions:actions}};
    if (req.path.endsWith('/orders')) return {body:{items:[],nextCursor:null}};
    assert.fail(req.path);
  });
  const routes = [];
  wx.navigateTo = wx.redirectTo = ({url}) => routes.push(url);
  const oldLink = page('chat'); oldLink.onLoad({view:'orders'}); await oldLink.onShow();
  const board = page('board'); board.setData({admitted:true}); board.openOrders();
  assert.deepEqual(routes, ['/pages/orders/index','/pages/orders/index']);
  assert.deepEqual(seen, []);
  await java.loginWechat();
  const orders = page('orders'); await orders.onShow();
  assert.equal(orders.data.error,''); assert.deepEqual(orders.data.items,[]);
  const chat = page('chat'); chat.onLoad({}); await chat.onShow();
  assert.equal(chat.data.realStatus,'approved');
  chat.quickOrders(); assert.equal(routes[2],'/pages/orders/index');
  assert.deepEqual(chat.data.turns,[]);
  chat.setData({turns:[{draft:{draftId:'first'}}]});
  await chat.submitOrder(tap({index:0,draftId:'first'})); await chat.send('今晚有什么饭');
  assert.equal(chat.confirmKeys.first, undefined);
  assert.equal(seen.filter(path=>path.endsWith('/orders')).length,1);
  assert.equal(seen.some(path=>path.endsWith('/messages') || path.endsWith('/confirm')),false);
  actions=['chat.send']; await chat.onShow(); assert.equal(chat.data.canChat,true); assert.equal(chat.data.canBook,false);
  actions=['drafts.create']; await chat.onShow(); assert.equal(chat.data.canChat,false); assert.equal(chat.data.canBook,true);
  status='revoked'; await chat.onShow();
  assert.equal(chat.data.canChat,false); assert.deepEqual(chat.data.turns,[]);
  await orders.onShow(); assert.equal(orders.data.restricted,true);
  assert.equal(seen.filter(path=>path.endsWith('/orders')).length,1);
});

test('本人订单显示后端金额与状态，翻页失败可重试，撤权后清除订单', async t => {
  let moreAttempts = 0, headAttempts = 0, deny = false;
  const order = { orderId:'10000000-0000-4000-8000-001122334455', title:'晚餐', status:'SUBMITTED', serviceDate:'2026-12-06',
    slot:'dinner', qty:2, unitPriceFen:1850, totalFen:3700, pickupNote:'东门' };
  environment(t, async req => {
    if (req.path.endsWith('/auth/wechat')) return {body:{accessToken:'test'}};
    assert.equal(req.method,'GET');
    if (req.path.endsWith('/me')) return {body:{status:'approved'}};
    if (req.path === '/api/v1/orders') {
      headAttempts++;
      return {body:{items:[order],nextCursor:'a+b/c'}};
    }
    assert.equal(req.path,'/api/v1/orders?cursor=a%2Bb%2Fc');
    if (deny) throw Object.assign(Error('住户资格已撤销'),{status:403});
    if (++moreAttempts === 1) throw Error('网络中断');
    return {body:{items:[order,{...order,orderId:'b',status:'COMPLETED'}],nextCursor:null}};
  });
  await java.loginWechat();
  const orders = page('orders');
  await orders.onShow(); let first = orders.data.items[0];
  assert.deepEqual([first.title,first.slotLabel,first.totalLabel,first.statusLabel,first.pickupNote],
    ['晚餐','晚餐','37 元','已提交','东门']);
  assert.equal(first.tail,'22334455');
  wx.setClipboardData=({data})=>assert.equal(data,order.orderId);
  orders.copyOrderNumber(tap({id:first.orderId}));
  await orders.more(); assert.match(orders.data.error,/网络中断/); assert.equal(orders.data.items.length,1);
  await orders.more(); assert.deepEqual(orders.data.items.map(row=>row.orderId),[order.orderId,'b']);
  assert.equal(orders.data.items[1].statusLabel,'已完成'); assert.equal(orders.data.next,'');
  let stopped = false; wx.stopPullDownRefresh=()=>{stopped=true;};
  await orders.onPullDownRefresh(); assert.equal(stopped,true); assert.equal(headAttempts,2);
  deny=true; await orders.more(); assert.deepEqual(orders.data.items,[]); assert.equal(orders.data.restricted,true);
});

test('订单空态按资格前往住户服务，加载与错误期间不跳转', async t => {
  let status = 'approved', offline = true, orderReads = 0;
  environment(t, async req => {
    if (req.path.endsWith('/auth/wechat')) return { body: { accessToken: 'test' } };
    if (req.path.endsWith('/me')) return { body: { status } };
    assert.equal(req.path, '/api/v1/orders');
    orderReads++;
    if (offline) throw Error('网络中断');
    return { body: { items: [], nextCursor: null } };
  });
  await java.loginWechat();
  const orders = page('orders');
  const stack = [orders], routes = [];
  global.getCurrentPages = () => stack;
  t.after(() => { delete global.getCurrentPages; });
  wx.redirectTo = ({ url }) => routes.push(url);
  wx.navigateBack = () => routes.push('back');

  const loading = orders.onShow();
  orders.openResident();
  await loading;
  assert.match(orders.data.error, /网络中断/);
  orders.openResident();
  assert.deepEqual(routes, []);

  offline = false;
  await orders.reload();
  assert.equal(orders.data.restricted, false);
  orders.openResident();
  assert.deepEqual(routes, ['/pages/resident/index']);
  const resident = { route: 'pages/resident/index', data: { preview: false, singleOffer: false } };
  stack.unshift(resident);
  orders.openResident();
  assert.equal(routes.at(-1), 'back');
  resident.data.singleOffer = true;
  orders.openResident();
  assert.equal(routes.at(-1), '/pages/resident/index');

  status = 'pending';
  await orders.reload();
  assert.equal(orderReads, 2);
  assert.equal(orders.data.restricted, true);
  orders.openResident();
  assert.equal(routes.length, 4);
  assert.equal(routes.at(-1), '/pages/resident/index');
});

test('离开订单页后到达的旧响应不会在返回时恢复旧订单', async t => {
  let finish, status = 'approved';
  environment(t, async req => {
    if (req.path.endsWith('/auth/wechat')) return {body:{accessToken:'test'}};
    if (req.path.endsWith('/me')) return {body:{status}};
    assert.equal(req.path,'/api/v1/orders');
    return new Promise(done=>{finish=done;});
  });
  await java.loginWechat();
  const orders=page('orders'); const first=orders.onShow();
  await new Promise(done=>setImmediate(done));
  orders.onHide(); status='pending'; await orders.onShow();
  finish({body:{items:[{orderId:'old'}],nextCursor:'old-page'}}); await first;
  assert.equal(orders.data.restricted,true); assert.deepEqual(orders.data.items,[]); assert.equal(orders.data.next,'');
});

test('本机开发者工具显式选择 D001 测试住户查餐和聊天，切回微信时重新取证', async t => {
  const seen = [];
  let wxLogins = 0;
  environment(t, async req => {
    seen.push(req);
    if (req.path === '/api/v1/dev/sessions') {
      assert.deepEqual(req.data, { persona: 'approved' });
      return { body: { accessToken: 'local-resident' } };
    }
    if (req.path === '/api/v1/auth/wechat') return { body: { accessToken: 'wechat-resident' } };
    if (req.path === '/api/v1/me') return { body: { status: 'approved', allowedActions: ['chat.send', 'drafts.create'] } };
    assert.equal(req.header.Authorization, 'Bearer local-resident');
    if (req.path === '/api/v1/offers') return { body: { items: [offer('2026-12-05', 'test-meal')] } };
    if (req.path === '/api/v1/chat/messages') return { body: { ...req.data, kind: 'text', text: '可以取餐', citations: [] } };
    assert.fail(req.path);
  });
  const previous = config.localTestResident;
  t.after(() => { config.localTestResident = previous; });
  global.wx.getAccountInfoSync = () => ({ miniProgram: { envVersion: 'develop' } });
  global.wx.login = ({success}) => { wxLogins++; success({code:'wx-code'}); };
  await java.loginDev();
  const entry = page('resident');
  entry.onLoad({});
  await Promise.all([entry.onShow(), java.getMe()]);
  assert.equal(wxLogins, 0);
  assert.equal(seen.filter(req => req.path === '/api/v1/dev/sessions').length, 1);
  assert.equal(entry.data.localTestResident, true);
  assert.equal(entry.data.canChat, true);
  assert.equal(entry.data.canBook, true);
  entry.selectOffer(tap({id:'test-meal'}));
  assert.equal(entry.data.selected.offerId, 'test-meal');
  const chat = page('chat');
  chat.onLoad({}); await chat.onShow(); await chat.send('怎么取餐？');
  assert.equal(chat.data.turns.at(-1).text, '可以取餐');
  config.localTestResident = false;
  await java.loginWechat();
  await java.getMe();
  assert.equal(wxLogins, 1);
  assert.equal(seen.at(-1).header.Authorization, 'Bearer wechat-resident');
  config.localTestResident = true;
  config.communityCode = 'D002';
  await java.loginWechat();
  await java.getMe();
  assert.equal(wxLogins, 2);
  assert.equal(seen.filter(req => req.path === '/api/v1/dev/sessions').length, 1);
});

test('菜单按分即时计算合计，限制份数并保留弱网重试的选择与幂等键', async t => {
  const drafts=[], routes=[];
  const dish={...offer('2026-12-06','chicken'),unitPriceFen:1685,remainingQty:2};
  const sold={...dish,offerId:'sold',remainingQty:0};
  environment(t,async req=>{
    if(req.path.endsWith('/auth/wechat')) return {body:{accessToken:'r'}};
    if(req.path.endsWith('/me')) return {body:{status:'approved',allowedActions:['drafts.create']}};
    if(req.path.endsWith('/offers')) return {body:{items:[dish,sold,{...dish,offerId:'many',remainingQty:8}]}};
    if(req.path.includes('serviceDate=')) return {body:{items:[]}};
    assert.equal(req.path,'/api/v1/order-drafts');
    drafts.push(req); if(drafts.length===1) throw Error('网络中断');
    return {body:{draftId:'test-draft'}};
  });
  wx.navigateTo=({url})=>routes.push(url);
  await java.loginWechat();
  const entry=page('resident');entry.onLoad({});await entry.onShow();
  entry.selectOffer(tap({id:'sold'}));assert.equal(entry.data.selected,null);
  entry.selectOffer(tap({id:'chicken'}));assert.equal(entry.data.totalLabel,'16.85 元');
  assert.deepEqual(entry.data.slots,['晚餐']);assert.equal(entry.data.maxQty,2);
  entry.changeQty(tap({delta:1}));entry.changeQty(tap({delta:1}));
  assert.equal(entry.data.qty,2);assert.equal(entry.data.totalLabel,'33.70 元');
  assert.equal(drafts.length,0);
  await entry.book();assert.equal(routes.length,0);assert.match(entry.data.bookingError,/网络中断/);
  assert.equal(entry.data.totalLabel,'33.70 元');await entry.book();
  assert.deepEqual(drafts[0].data,{offerId:'chicken',slot:'dinner',qty:2});
  assert.equal(drafts[0].header['Idempotency-Key'],drafts[1].header['Idempotency-Key']);
  await entry.book();
  assert.equal(drafts.length,2);
  assert.deepEqual(routes,['/pages/chat/index?handoff=1']);
  entry.selectOffer(tap({id:'many'}));for(let i=0;i<7;i++)entry.changeQty(tap({delta:1}));
  assert.equal(entry.data.qty,5);assert.equal(entry.data.totalLabel,'84.25 元');
  await entry.selectDate(choose('2099-02-01'));assert.deepEqual(entry.data.offers,[]);assert.equal(entry.data.selected,null);
  await entry.clearDate();assert.equal(entry.data.offers.length,3);
});

test('准备草稿时切到我的订单，迟到的草稿不会抢回页面、留下核对卡或阻塞返回刷新', async t => {
  const routes = [];
  const model = require('../miniprogram/chat-model');
  let finish, reads = 0, writes = 0;
  environment(t, async req => {
    if (req.path.endsWith('/auth/wechat')) return {body:{accessToken:'test'}};
    if (req.path.endsWith('/me')) return {body:{status:'approved',allowedActions:['drafts.create']}};
    if (req.path.endsWith('/offers')) return {body:{items:[offer('2026-12-06', 'meal-' + ++reads)]}};
    assert.equal(req.path, '/api/v1/order-drafts');
    writes++;
    return new Promise(done => { finish = done; });
  });
  wx.navigateTo = ({url}) => routes.push(url);
  await java.loginWechat();
  const view = page('resident');
  view.onLoad({});
  await view.onShow();
  view.selectOffer(tap({id:'meal-1'}));
  const pending = view.book();
  await view.book();
  await new Promise(done => setImmediate(done));
  view.openOrders();
  view.onHide();
  await view.onShow();
  finish({body:{draftId:'old-draft'}});
  await pending;
  assert.equal(writes, 1);
  assert.deepEqual(routes, ['/pages/orders/index']);
  assert.equal(model.consume(), null);
  assert.equal(view.data.offers[0].offerId, 'meal-2');
  assert.equal(view.data.selected, null);
  assert.equal(view.data.busy || view.data.preparingDraft, false);
});

test('切换住户后旧菜单响应不能影响新的申请页，也不带出上一位的昵称和楼栋', async t => {
  let finish, login = 0;
  environment(t, async req => {
    if (req.path.endsWith('/auth/wechat')) return {body:{accessToken:'test-' + ++login}};
    if (req.path.endsWith('/auth/logout')) return {status:204};
    if (req.path.endsWith('/me')) return {body:login === 1
      ? {status:'approved',nickname:'原住户',allowedActions:['drafts.create']}
      : {status:'new'}};
    assert.equal(req.path, '/api/v1/offers');
    return new Promise(done => { finish = done; });
  });
  await java.loginWechat();
  const view = page('resident');
  view.onLoad({});
  const pending = view.onShow();
  await new Promise(done => setImmediate(done));
  assert.equal(view.data.nickname, '原住户');
  view.setData({building:'原楼栋'});
  view.onHide();
  await java.logout();
  await java.loginWechat();
  await view.onShow();
  finish({body:{items:[offer('2026-12-06', 'old')]}});
  await pending;
  assert.equal(view.data.status, 'new');
  assert.deepEqual(view.data.offers, []);
  assert.equal(view.data.nickname + view.data.building + view.data.error, '');
  assert.equal(view.data.canBook || view.data.busy, false);
});

test('复制订单号失败时可以直接查看完整编号', t => {
  environment(t, () => assert.fail('复制订单号无需请求服务'));
  wx.setClipboardData = opt => opt.fail();
  const orders=page('orders');
  orders.copyOrderNumber(tap({id:'order-0123456789'}));
  assert.equal(orders.data.visibleOrderNumber,'order-0123456789');
  orders.onHide();
  assert.equal(orders.data.visibleOrderNumber,'');
});

test('菜单翻页断网保留选择，403 或会话切换清除菜单和手动预订状态', async t => {
  environment(t, async () => assert.fail('不应在资格变化后继续请求'));
  const item = {offerId:'o', slots:['dinner'], unitPriceFen:2400, remainingQty:2};
  const entry = page('resident');
  entry.onLoad({});
  for (const denial of [{status:403}, {code:'SESSION'}]) {
    entry.profile({status:'approved',allowedActions:['chat.send','drafts.create']});
    entry.setData({offers:[item],next:'more',pickup:[{label:'取餐点'}],pickupNext:'p2',servicesOpen:true});
    entry.startSelection(item);
    entry.attempt = {key:'session-bound'};
    let error = {code:'NETWORK'};
    entry.reader = {listOffers:async()=>{throw Object.assign(Error('请求失败'),error);}};
    await entry.more();
    assert.equal(entry.data.selected.offerId,'o');
    assert.equal(entry.data.next,'more');
    error = denial;
    await entry.more();
    assert.notEqual(entry.data.status,'approved');
    assert.deepEqual(entry.data.offers,[]);
    assert.deepEqual(entry.data.pickup,[]);
    assert.equal(entry.data.next,'');
    assert.equal(entry.data.pickupNext,'');
    assert.equal(entry.data.selected,null);
    assert.equal(entry.attempt,null);
    assert.equal(entry.data.canChat || entry.data.canBook,false);
  }
});

test('我供应的只读本人供餐订单，切换清空游标、单号并保留同栏翻页重试', async t => {
  const reads = [];
  let attempts = 0;
  const meal = {orderId:'seller-00000001',title:'手工面',serviceDate:'2026-12-12',
    slot:'lunch',qty:2,unitPriceFen:1685,totalFen:3370,status:'SUBMITTED',pickupNote:'东门'};
  environment(t, async req => {
    if (req.path.endsWith('/auth/wechat')) return {body:{accessToken:'test'}};
    assert.equal(req.method,'GET');
    if (req.path.endsWith('/me')) return {body:{status:'approved',allowedActions:[]}};
    reads.push(req.path);
    if (req.path === '/api/v1/orders') return {body:{items:[{...meal,orderId:'mine'}],nextCursor:'buyer-next'}};
    if (req.path === '/api/v1/seller/orders') return {body:{items:[meal],nextCursor:'s+a/b'}};
    assert.equal(req.path,'/api/v1/seller/orders?cursor=s%2Ba%2Fb');
    if (!attempts++) throw Error('断网');
    return {body:{items:[meal,{...meal,orderId:'seller-2',status:'CANCELLED'}]}};
  });
  await java.loginWechat();
  const orders = page('orders');
  await orders.onShow();
  assert.equal(orders.data.side,'buyer');
  orders.setData({visibleOrderNumber:'mine'});
  const switching = orders.switchSide(tap({side:'seller'}));
  assert.deepEqual(orders.data.items,[]);
  assert.equal(orders.data.next,'');
  assert.equal(orders.data.visibleOrderNumber,'');
  await switching;
  const first = orders.data.items[0];
  assert.deepEqual([first.title,first.slotLabel,first.qty,first.totalLine,first.pickupNote,first.tail],
    ['手工面','午餐',2,'合计 33.70 元','东门','00000001']);
  await orders.switchSide(tap({side:'seller'}));
  await orders.switchSide(tap({side:'invalid'}));
  await orders.more();
  assert.equal(orders.data.error,'断网');
  assert.equal(orders.data.next,'s+a/b');
  await orders.more();
  assert.deepEqual(orders.data.items.map(i=>i.statusLabel),['已提交','已取消']);
  await orders.switchSide(tap({side:'buyer'}));
  assert.deepEqual(orders.data.items.map(i=>i.orderId),['mine']);
  assert.deepEqual(reads,['/api/v1/orders','/api/v1/seller/orders',
    '/api/v1/seller/orders?cursor=s%2Ba%2Fb','/api/v1/seller/orders?cursor=s%2Ba%2Fb','/api/v1/orders']);
});

test('供餐与预订快速切换时旧列表、旧失败及延迟复制回调均不覆盖新栏', async t => {
  let finish, reject, failCopy;
  environment(t, async req => {
    if (req.path.endsWith('/auth/wechat')) return {body:{accessToken:'test'}};
    if (req.path.endsWith('/me')) return {body:{status:'approved'}};
    if (req.path === '/api/v1/orders' && !finish) return new Promise(resolve=>{finish=resolve;});
    if (req.path.endsWith('cursor=late')) return new Promise((_,fail)=>{reject=fail;});
    const seller = req.path.includes('/seller/');
    return {body:{items:[{orderId:seller?'s':'b'}],nextCursor:seller?'late':null}};
  });
  await java.loginWechat();
  const orders = page('orders');
  const buyer = orders.onShow();
  await new Promise(done=>setImmediate(done));
  await orders.switchSide(tap({side:'seller'}));
  finish({body:{items:[{orderId:'old'}],nextCursor:'old'}});
  await buyer;
  assert.equal(orders.data.items[0].orderId,'s');
  wx.setClipboardData = opt=>{failCopy=opt.fail;};
  orders.copyOrderNumber(tap({id:'s'}));
  const seller = orders.more();
  await new Promise(done=>setImmediate(done));
  await orders.switchSide(tap({side:'buyer'}));
  reject(Object.assign(Error('旧请求已拒绝'),{status:403}));
  failCopy();
  await seller;
  assert.deepEqual(orders.data.items.map(i=>i.orderId),['b']);
  assert.equal(orders.data.restricted,false);
  assert.equal(orders.data.visibleOrderNumber,'');
  assert.equal(orders.data.error,'');
});

test('供餐空态不跳去买餐，待审不读单，翻页撤权清除订单、游标和复制信息', async t => {
  let status='approved', empty=true, reads=0, failCopy;
  environment(t, async req => {
    if (req.path.endsWith('/auth/wechat')) return {body:{accessToken:'test'}};
    if (req.path.endsWith('/me')) return {body:{status}};
    assert.equal(req.method,'GET');
    reads++;
    if (req.path.endsWith('cursor=next')) throw Object.assign(Error('资格已撤销'),{status:403});
    return {body:empty ? {items:[]} : {items:[{orderId:'s'}],nextCursor:'next'}};
  });
  await java.loginWechat();
  const orders = page('orders');
  await orders.switchSide(tap({side:'seller'}));
  assert.equal(orders.data.side,'seller');
  assert.equal(orders.data.restricted,false);
  assert.deepEqual(orders.data.items,[]);
  wx.redirectTo=()=>assert.fail('供餐空态不能跳去买餐');
  orders.openResident();
  empty=false;
  await orders.reload();
  wx.setClipboardData=opt=>{failCopy=opt.fail;};
  orders.copyOrderNumber(tap({id:'s'}));
  orders.setData({visibleOrderNumber:'s'});
  await orders.more();
  failCopy();
  assert.equal(orders.data.restricted,true);
  assert.deepEqual(orders.data.items,[]);
  assert.equal(orders.data.next,'');
  assert.equal(orders.data.visibleOrderNumber,'');
  status='pending';
  await orders.reload();
  assert.equal(orders.data.restricted,true);
  assert.equal(reads,3);
});
