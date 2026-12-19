const test = require('node:test');
const assert = require('node:assert/strict');
const { readFileSync } = require('node:fs');
const java = require('../miniprogram/java-client');

const tap = dataset => ({currentTarget:{dataset}});
const pick = value => ({detail:{value}});
const root = '/api/v1/meal-rankings?date=';
const day = '2026-01-01';
const items = [
  {rank:1, title:'番茄牛腩饭', portions:16},
  {rank:2, title:'山药排骨汤', portions:8},
  {rank:2, title:'韭菜鸡蛋水饺', portions:8}
];
function page(name = 'rankings') {
  let view;
  global.Page = def => {
    view = {...def, data:structuredClone(def.data), setData(data) { Object.assign(this.data, data); }};
  };
  const file = require.resolve('../miniprogram/pages/' + name + '/index');
  delete require.cache[file];
  require(file);
  view.onLoad?.({});
  return view;
}
async function setup(t, login = true) {
  const fx = {now:Date.parse('2025-12-31T16:00:00Z'), calls:[], routes:[], stopped:0,
    load:(date, slot) => ({date, slot, items})};
  t.mock.method(Date, 'now', () => fx.now);
  t.mock.method(global, 'setTimeout', (callback, delay) => fx.timer = {callback, delay});
  t.mock.method(global, 'clearTimeout', handle => { if (handle === fx.timer) fx.timer = null; });
  global.wx = {
    getDeviceInfo:() => ({platform:'devtools'}),
    getAccountInfoSync:() => ({miniProgram:{envVersion:'develop'}}),
    navigateTo:({url}) => fx.routes.push(url), reLaunch:({url}) => fx.routes.push(url),
    stopPullDownRefresh:() => fx.stopped++
  };
  java.reset();
  java.setTransport(async req => {
    if (req.path.endsWith('/dev/sessions')) return {body:{accessToken:'test-only'}};
    if (req.path.endsWith('/auth/logout')) return {status:204};
    fx.calls.push(req);
    const params = new URL(req.path, 'https://example.test').searchParams;
    return {body:await fx.load(params.get('date'), params.get('slot'))};
  });
  t.after(() => { java.reset(); delete global.wx; delete global.Page; });
  if (login) await java.loginDev();
  return fx;
}

test('大厅和菜单均能进入销量榜，示例、只读预览和未审核状态不提供入口', async t => {
  const fx = await setup(t);
  const route = '/pages/rankings/index';
  assert.ok(require('../miniprogram/app.json').pages.includes(route.slice(1)));
  const board = page('board'), menu = page('resident');
  for (const name of ['board', 'resident']) {
    const template = readFileSync(require.resolve('../miniprogram/pages/' + name + '/index.wxml'), 'utf8');
    assert.match(template, /bindtap="openRankings"/);
    assert.match(template, /销量榜/);
  }
  board.openRankings(); menu.openRankings();
  board.setData({admitted:true, sample:true}); menu.setData({status:'approved', preview:true});
  board.openRankings(); menu.openRankings();
  assert.deepEqual(fx.routes, []);
  board.setData({sample:false, javaMode:true}); menu.setData({preview:false});
  board.openRankings(); menu.openRankings();
  assert.deepEqual(fx.routes, [route, route]);
});

test('默认按北京时间今天查全天，沿用住户令牌，标注并列、展示份数且仅保留榜单字段', async t => {
  const fx = await setup(t), view = page();
  fx.load = (date,slot) => ({date,slot,items:items.map(row => ({...row,memberId:'private'}))});
  await view.onShow();
  assert.equal(fx.calls.length, 1);
  assert.equal(fx.calls[0].method, 'GET');
  assert.equal(fx.calls[0].path, root + day);
  assert.equal(fx.calls[0].header.Authorization, 'Bearer test-only');
  assert.equal(view.data.date, day);
  assert.equal(view.data.today, day);
  assert.deepEqual(view.data.items.map(row => [row.title, row.rank, row.portions, row.tied]), [
    ['番茄牛腩饭',1,16,false], ['山药排骨汤',2,8,true], ['韭菜鸡蛋水饺',2,8,true]
  ]);
  assert.ok(!JSON.stringify(view.data).includes('private'));
});

test('昨天和前后日跨年，切换餐次保留日期，日期选择允许闰日且禁止未来和无效输入', async t => {
  const fx = await setup(t), view = page();
  await view.onShow();
  await view.stepDay(tap({step:1}));
  await view.stepDay(tap({step:-1}));
  await view.selectSlot(tap({slot:'lunch'}));
  await view.selectSlot(tap({slot:'dinner'}));
  await view.selectSlot(tap({slot:'bad'}));
  await view.selectDate(pick('2025-02-29'));
  await view.selectDate(pick('2026-01-02'));
  await view.selectDate(pick('2024-02-29'));
  await view.stepDay(tap({step:'1'}));
  await view.goToday();
  await view.selectSlot(tap({slot:''}));
  assert.deepEqual(fx.calls.map(r => r.path.slice(root.length)), [
    day,'2025-12-31','2025-12-31&slot=lunch','2025-12-31&slot=dinner',
    '2024-02-29&slot=dinner','2024-03-01&slot=dinner',day+'&slot=dinner',day
  ]);
  fx.now += 86400000;
  await view.onPullDownRefresh();
  assert.equal(view.data.date,'2026-01-02');
  assert.equal(fx.stopped,1);
  fx.now += 86400000;
  await view.selectSlot(tap({slot:'lunch'}));
  assert.equal(fx.calls.at(-1).path,root+'2026-01-03&slot=lunch');
});

test('停留在榜单跨过北京时间午夜，自动跟随今天与当前餐次，隐藏后停止更新', async t => {
  const fx = await setup(t), view = page();
  fx.now = Date.parse('2026-01-01T15:59:59.500Z');
  await view.onShow();
  await view.selectSlot(tap({slot:'dinner'}));
  assert.equal(fx.timer.delay, 500);
  fx.now += 500;
  await fx.timer.callback();
  assert.equal(fx.calls.at(-1).path, root + '2026-01-02&slot=dinner');
  assert.equal(view.data.dayName, '今天');
  assert.equal(view.data.date, '2026-01-02');
  await view.stepDay(tap({step:-1}));
  assert.equal(view.data.dayName, '昨天');
  const count = fx.calls.length;
  fx.now += 86400000;
  await fx.timer.callback();
  assert.equal(view.data.date, day);
  assert.equal(view.data.today, '2026-01-03');
  assert.equal(view.data.dayName, '');
  const last = fx.timer;
  view.onHide();
  assert.equal(fx.timer, null);
  await last.callback();
  assert.equal(fx.calls.length, count);
  assert.deepEqual(view.data.items, []);
});

test('切换日期中清空旧榜，网络失败可重试，空榜和接口异常状态分开', async t => {
  const fx = await setup(t), view = page();
  await view.onShow();
  fx.load = () => { throw new Error('network error'); };
  const request = view.stepDay(tap({step:-1}));
  assert.deepEqual(view.data.items, []);
  assert.ok(view.data.busy);
  await request;
  assert.ok(view.data.error);
  assert.ok(!view.data.busy);
  fx.load = (date,slot) => ({date,slot,items:[]});
  await view.reload();
  assert.equal(fx.calls.at(-1).path,root+'2025-12-31');
  assert.deepEqual(view.data.items, []);
  assert.equal(view.data.error,'');
  for (const response of [{date:day,slot:null,items},{date:'2025-12-31',slot:'dinner',items},
    {items:[{rank:1,title:'异常份数',portions:-1}]}, {items:[items[1]]}, {items:[...items,items[0]]}]) {
    fx.load = (date,slot) => ({date,slot,...response});
    await view.reload();
    assert.deepEqual(view.data.items, []);
    assert.ok(view.data.error);
  }
});

test('较慢的上次请求不能覆盖新榜，隐藏和重新登录使待返回的请求失效', async t => {
  const fx = await setup(t), view = page();
  for (const change of ['meal','hide','account']) {
    let resume;
    const pending = new Promise(resolve => { resume = resolve; });
    fx.load = async (date,slot) => { await pending; return {date, slot, items}; };
    const slow = view.onShow();
    await new Promise(r => setImmediate(r));
    if (change === 'meal') {
      fx.load = (date,slot) => ({date,slot,items:[]});
      await view.selectSlot(tap({slot:'dinner'}));
    } else if (change === 'hide') view.onHide();
    else { await java.logout(); await java.loginDev(); }
    resume();
    await slow;
    assert.deepEqual(view.data.items, []);
    assert.ok(!view.data.busy);
  }
});

test('撤权响应即使晚到也会清空当前榜单，重新进入后再查资格', async t => {
  const fx = await setup(t), view = page();
  let reject;
  fx.load = () => new Promise((_, fail) => { reject = fail; });
  const first = view.onShow();
  await new Promise(r => setImmediate(r));
  fx.load = (date,slot) => ({date,slot,items});
  await view.selectSlot(tap({slot:'lunch'}));
  assert.equal(view.data.items.length,3);
  reject(Object.assign(new Error(),{status:403}));
  await first;
  assert.deepEqual(view.data.items,[]);
  assert.ok(view.data.restricted);
  await view.onHide();
  await view.onShow();
  assert.equal(view.data.items.length,3);
});

test('直接进入时未登录会跳转，登录过期时不会残留榜单或转用演示身份', async t => {
  const fx = await setup(t,false), view = page();
  await view.onShow();
  assert.equal(fx.calls.length,0);
  assert.match(fx.routes[0],/^\/pages\/login\/index/);
  await java.loginDev();
  await view.onShow();
  assert.equal(view.data.items.length,3);
  let reject;
  fx.load = () => new Promise((_, fail) => { reject = fail; });
  const first = view.reload();
  await new Promise(r => setImmediate(r));
  fx.load = (date,slot) => ({date,slot,items});
  await view.selectSlot(tap({slot:'lunch'}));
  assert.equal(view.data.items.length,3);
  reject(Object.assign(new Error(),{status:401}));
  await first;
  assert.deepEqual(view.data.items,[]);
  assert.equal(java.isLoggedIn(),false);
  assert.match(fx.routes.at(-1),/reason=expired/);
});
