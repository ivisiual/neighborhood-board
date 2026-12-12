const test = require('node:test');
const assert = require('node:assert/strict');
const { readFileSync } = require('node:fs');
const java = require('../miniprogram/java-client');
const config = require('../miniprogram/config');

async function board(t, { request, cloud } = {}) {
  const redirects = [];
  const scrolls = [];
  const uiPath = require.resolve('../miniprogram/ui');
  const pagePath = require.resolve('../miniprogram/pages/board/index');
  const previousEnv = config.env;
  config.env = cloud ? 'test' : '';
  delete require.cache[uiPath];
  delete require.cache[pagePath];
  global.wx = {
    getDeviceInfo: () => ({platform:'devtools'}),
    getAccountInfoSync: () => ({miniProgram:{envVersion:'develop'}}),
    reLaunch: ({url}) => redirects.push(url),
    pageScrollTo: options => scrolls.push(options),
    cloud: {callFunction: async ({data}) => ({result:await cloud(data.action, data.data)})}
  };
  java.reset();
  java.setTransport(async q => {
    if (q.path.endsWith('/dev/sessions')) return {body:{accessToken:'test'}};
    if (q.path.endsWith('/me')) return {body:{status:'approved',admin:true}};
    return {body:await request(q.path)};
  });
  let page;
  global.Page = definition => {
    page = {...definition, data:structuredClone(definition.data), setData(patch) {
      for (const [key, value] of Object.entries(patch)) {
        const index = /^items\[(\d+)\]$/.exec(key);
        if (index) this.data.items[Number(index[1])] = value;
        else this.data[key] = value;
      }
    }};
  };
  require(pagePath);
  page.onLoad({});
  t.after(() => {
    config.env = previousEnv;
    java.reset();
    delete require.cache[uiPath];
    delete require.cache[pagePath];
    delete global.Page;
    delete global.wx;
  });
  if (!cloud) await java.loginDev();
  return {page, redirects, scrolls};
}

const post = postId => ({postId, title:postId, state:'open', category:'idle', subtype:'books'});
const ids = page => page.data.items.map(item => item.id);
const waitForRequest = () => new Promise(resolve => setImmediate(resolve));

test('大厅翻页错误提示可读屏，重新加载下一页与首屏重新加载使用各自的入口', () => {
  const template = readFileSync(require.resolve('../miniprogram/pages/board/index.wxml'), 'utf8');
  const footer = template.match(/<view wx:if="{{next}}">([\s\S]*?)<view wx:elif="{{error}}"[^>]*>([\s\S]*?)<\/button>/);
  assert.ok(footer);
  assert.match(footer[1], /aria-role="alert"[^>]*>{{error}}/);
  assert.equal((footer[1].match(/<button\b/g) || []).length, 1);
  assert.match(footer[1], /bindtap="more"[^>]*>[^<]*重新加载下一页/);
  assert.match(footer[2], /bindtap="reload"[^>]*>重新加载$/);
});

test('筛选结果翻页断网保留帖子和原游标，重试只取下一页并去除同页与跨页重复', async t => {
  const paths = [];
  let rejectPage;
  const {page,scrolls} = await board(t, {request(path) {
    paths.push(path);
    if (!path.includes('cursor=')) return {items:[post('a'),post('a')], nextCursor:'p2'};
    if (paths.length === 2) return new Promise((resolve,reject) => { rejectPage = reject; });
    return {items:[post('a'),post('b'),post('b'),post('c')], nextCursor:''};
  }});
  page.savedFilters = {idle:{min:'',max:'',date:'',type:'books'}};
  await page.selectCategory('idle');
  assert.deepEqual(ids(page), ['a']);
  const firstPage = page.data.items;
  const loading = page.more();
  await page.more();
  await waitForRequest();
  rejectPage(new Error('网络已断开'));
  await loading;
  assert.equal(page.data.items, firstPage);
  assert.equal(page.data.next, 'p2');
  assert.match(page.data.error, /网络/);
  assert.equal(page.data.filterSummary, '图书');
  await page.more();
  assert.equal(page.data.items, firstPage);
  assert.deepEqual(ids(page), ['a','b','c']);
  assert.equal(page.data.error, '');
  assert.equal(page.data.next, '');
  assert.deepEqual(paths, ['/api/v1/posts?category=idle&subtype=books',
    '/api/v1/posts?category=idle&cursor=p2&subtype=books','/api/v1/posts?category=idle&cursor=p2&subtype=books']);
  assert.deepEqual(scrolls, []);
});

test('Java 失去身份或资格时清除已有帖子、翻页与住户入口', async t => {
  for (const error of [{status:401}, {status:403}, {code:'SESSION'}]) {
    await t.test(String(error.status || error.code), async t => {
      const {page} = await board(t, {request(path) {
        if (!path.includes('cursor=') && !path.includes('/photos/')) return {items:[post('a')], nextCursor:'p2'};
        if (error.code && path.includes('cursor=')) return {items:[{...post('b'),photos:[{photoId:'photo'}]}]};
        throw Object.assign(new Error('身份已变更'),error);
      }});
      await page.onShow();
      assert.equal(page.data.admin, true);
      await page.more();
      assert.deepEqual(ids(page), []);
      assert.equal(page.data.next, '');
      assert.equal(page.data.admin, false);
      assert.equal(page.data.admitted, false);
      assert.match(page.data.error, /身份/);
    });
  }
});

test('云端迟到的会员错误不能打断新栏目或已离开的页面，当前会员失效才返回资格入口', async t => {
  for (const change of ['category','hide','unload','current']) {
    await t.test(change, async t => {
      let release;
      const {page,redirects} = await board(t, {cloud(action, query) {
        if (action === 'session') return {ok:true, data:{status:'approved', admin:true}};
        if (query.cursor) return new Promise(resolve => { release = resolve; });
        return {ok:true, data:{items:[{id:query.category || 'a',category:'idle',price:'1'}], next:'p2'}};
      }});
      await page.onShow();
      const loading = page.more();
      if (change === 'category') await page.selectCategory('idle');
      if (change === 'hide') page.onHide();
      if (change === 'unload') page.onUnload();
      const before = structuredClone(page.data);
      release({ok:false, code:'MEMBERSHIP', message:'入区资格已变更'});
      await loading;
      if (change === 'current') {
        assert.deepEqual(redirects, ['/pages/gate/index']);
        assert.deepEqual(ids(page), []);
        assert.equal(page.data.next, '');
        assert.equal(page.data.admitted, false);
        assert.equal(page.data.admin, false);
      } else {
        assert.deepEqual(redirects, []);
        assert.deepEqual(page.data, before);
      }
    });
  }
});

test('首屏断网重试后进入餐食降级，过滤空页，翻页失败重试保留原餐卡', async t => {
  const paths = [];
  let postRead = 0;
  let offerRetry = false;
  const meal = (id,slot) => ({offerId:id,title:id,slots:[slot],unitPriceFen:1800,remainingQty:1});
  const {page} = await board(t, {request(path) {
    paths.push(path);
    if (path.startsWith('/api/v1/posts')) {
      if (!postRead++) throw new Error('网络已断开');
      throw Object.assign(new Error('帖子服务暂未开放'),{status:404});
    }
    if (path === '/api/v1/offers') return {items:[meal('skip','lunch')], nextCursor:'dinner'};
    if (path === '/api/v1/offers?cursor=dinner') return {items:[meal('a','dinner')], nextCursor:'second'};
    assert.equal(path,'/api/v1/offers?cursor=second');
    if (!offerRetry) { offerRetry = true; throw new Error('网络已断开'); }
    return {items:[meal('a','dinner'),meal('b','dinner'),meal('b','dinner')], nextCursor:null};
  }});
  page.savedFilters = {meal:{min:'',max:'',date:'',type:'dinner'}};
  await page.selectCategory('meal');
  assert.match(page.data.error,/网络/);
  assert.equal(page.data.next,'');
  await page.reload();
  assert.equal(page.data.menuOnly,true);
  assert.deepEqual(ids(page),['a']);
  await page.more();
  assert.deepEqual(ids(page),['a']);
  assert.equal(page.data.next,'second');
  await page.more();
  assert.deepEqual(ids(page),['a','b']);
  assert.equal(page.data.next,'');
  assert.deepEqual(paths.slice(2),['/api/v1/offers','/api/v1/offers?cursor=dinner',
    '/api/v1/offers?cursor=second','/api/v1/offers?cursor=second']);
});

test('帖子翻页遇到路由故障时保留帖子，重试不会把帖子游标用于餐食接口', async t => {
  const paths = [];
  const {page} = await board(t, {request(path) {
    paths.push(path);
    if (paths.length === 1) return {items:[post('a')], nextCursor:'posts-2'};
    if (paths.length === 2) throw Object.assign(new Error('帖子路由未开放'), {status:404});
    return {items:[post('b')], nextCursor:null};
  }});
  await page.onShow();
  await page.more();
  assert.equal(page.data.menuOnly, false);
  assert.match(page.data.error, /路由/);
  assert.deepEqual(ids(page), ['a']);
  await page.more();
  assert.deepEqual(ids(page), ['a','b']);
  assert.deepEqual(paths, ['/api/v1/posts','/api/v1/posts?cursor=posts-2','/api/v1/posts?cursor=posts-2']);
});

test('其他云端调用仍然按默认行为回到入区页', async t => {
  const {redirects} = await board(t, {cloud:() => ({ok:false, code:'MEMBERSHIP', message:'资格已变更'})});
  const {api} = require('../miniprogram/ui');
  await assert.rejects(api('feed'), {code:'MEMBERSHIP'});
  assert.deepEqual(redirects,['/pages/gate/index']);
});

test('重复分页游标停在已有列表，并允许从首屏刷新', async t => {
  const calls=[];
  const {page} = await board(t,{request(path){
    calls.push(path);
    return {items:[post('a')],nextCursor:'same'};
  }});
  await page.onShow(); await page.more(); await page.more();
  assert.equal(calls.length,2);
  assert.deepEqual(ids(page),['a']);
  assert.equal(page.data.next,'');
  assert.match(page.data.error,/刷新/);
  await page.reload();
  assert.equal(page.data.next,'same');
  assert.equal(page.data.error,'');
});

test('重新查询资格失败时收起上次的管理入口', async t=>{
  const {page} = await board(t,{request:()=>({items:[post('a')]})});
  await page.onShow();
  assert.ok(page.data.admin);
  t.mock.method(java,'getMe',async()=>{throw Object.assign(Error('无法查询资格'),{code:'NETWORK'});});
  await page.reload();
  assert.equal(page.data.admitted,false);
  assert.equal(page.data.admin,false);
  assert.match(page.data.error,/资格/);
});
