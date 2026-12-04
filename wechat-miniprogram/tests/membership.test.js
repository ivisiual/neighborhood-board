const test = require('node:test');
const assert = require('node:assert/strict');
const java = require('../miniprogram/java-client');
const config = require('../miniprogram/config');

function page(name) {
  let instance;
  global.Page = spec => {
    instance = { ...spec, data: structuredClone(spec.data), setData(patch) { Object.assign(this.data, patch); } };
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
test('并发微信登录只兑换一次，401 后刷新身份，旧请求不会清掉新会话', async t => {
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
  assert.deepEqual(await Promise.all([java.ensureSession(), java.ensureSession()]), ['s1','s1']);
  const stale = java.listOrders();
  await new Promise(done => setImmediate(done));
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
  const entry = page('resident'); entry.onLoad({}); await entry.onShow();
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
  assert.deepEqual(routes, ['/pages/chat/index', '/pages/chat/index?view=orders']);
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
  assert.equal(await java.ensureSession(),'preview-3'); // Interactive and read-only clients acquired separate sessions.
  const previousMode = config.localTestResident;
  t.after(() => { config.localTestResident = previousMode; });
  config.localTestResident = false;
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
  const chat = page('chat'); chat.onLoad({view:'orders'}); await chat.onShow();
  assert.equal(chat.data.realStatus,'approved');
  assert.deepEqual(chat.data.turns.map(t=>t.text),['我的订单','你还没有订单。']);
  chat.setData({turns:[{draft:{draftId:'first'}}]});
  await chat.submitOrder(tap({index:0})); await chat.send('今晚有什么饭');
  assert.equal(chat.confirmKeys.first, undefined);
  assert.equal(seen.filter(path=>path.endsWith('/orders')).length,1);
  assert.equal(seen.some(path=>path.endsWith('/messages') || path.endsWith('/confirm')),false);
  actions=['chat.send']; await chat.onShow(); assert.equal(chat.data.canChat,true); assert.equal(chat.data.canBook,false);
  actions=['drafts.create']; await chat.onShow(); assert.equal(chat.data.canChat,false); assert.equal(chat.data.canBook,true);
  status='revoked'; await chat.onShow();
  assert.equal(chat.data.canChat,false); assert.deepEqual(chat.data.turns,[]);
  assert.equal(seen.filter(path=>path.endsWith('/orders')).length,1);
});

test('本机开发者工具直接以 D001 测试住户查餐和聊天，切回微信时重新取证', async t => {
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
  await java.getMe();
  assert.equal(wxLogins, 1);
  assert.equal(seen.at(-1).header.Authorization, 'Bearer wechat-resident');
  config.localTestResident = true;
  config.communityCode = 'D002';
  await java.getMe();
  assert.equal(wxLogins, 2);
  assert.equal(seen.filter(req => req.path === '/api/v1/dev/sessions').length, 1);
});
