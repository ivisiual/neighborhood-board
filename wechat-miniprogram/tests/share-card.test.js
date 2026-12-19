const test = require('node:test');
const assert = require('node:assert/strict');
const config = require('../miniprogram/config');
const java = require('../miniprogram/java-client');
const events = require('../miniprogram/client-events');

const id = 'fa3bbbe2-c1b3-4dd1-85ea-dee37790aeb4';
const path = '/pages/detail/index?id=' + id;
const logo = '/assets/share.png';
const invite = {title:'邀请你加入邻里集', path:'/pages/gate/index?source=invite', imageUrl:logo};
const settle = () => new Promise(resolve => setImmediate(resolve));

function page(name, params) {
  let view;
  global.Page = definition => {
    view = {...definition, data:structuredClone(definition.data), setData(patch) { Object.assign(this.data, patch); }};
  };
  const module = require.resolve('../miniprogram/pages/' + name + '/index');
  delete require.cache[module];
  require(module);
  view.onLoad(params);
  return view;
}

function host(t, cloud = false) {
  const previous = config.env;
  config.env = cloud ? 'test' : '';
  const ui = require.resolve('../miniprogram/ui');
  delete require.cache[ui];
  t.mock.method(events, 'track', () => {});
  java.reset();
  const log = {routes:[], calls:[], writes:[], removed:[], exports:[], drawings:[], status:'approved',
    thumbnail:'data:image/jpeg;base64,AQID',
    post:{postId:id, title:'个人信息 13800000000', authorLabel:'私人昵称', body:'仅限住户',
      category:'idle', state:'open', photos:[{photoId:'first'},{photoId:'second'}]}};
  const canvas = {
    createImage() {
      return {width:320, height:180, set src(path) {
        assert.equal(path, log.writes.at(-1).filePath);
        if (log.badImage) this.onerror(); else this.onload();
      }};
    },
    getContext() { return {fillRect() {}, drawImage(image, ...args) { log.drawings.push(args); }}; }
  };
  global.wx = {
    env:{ USER_DATA_PATH:'wxfile://usr' },
    getDeviceInfo: () => ({platform:'devtools'}),
    getAccountInfoSync: () => ({miniProgram:{envVersion:'develop'}}),
    reLaunch: ({url}) => log.routes.push(url),
    getFileSystemManager: () => ({
      writeFile(options) { log.writes.push(options); options.success(); },
      unlink({filePath}) { log.removed.push(filePath); }
    }),
    createSelectorQuery: () => ({
      in() { return this; }, select(selector) { assert.equal(selector, '#photoCanvas'); return this; },
      fields() { return this; }, exec(done) { done([{node:canvas}]); }
    }),
    canvasToTempFilePath(options) { log.exports.push(options); }
  };
  java.setTransport(async req => {
    log.calls.push(req.path);
    if (req.path.endsWith('dev/sessions')) return {body:{accessToken:'demo-secret'}};
    if (req.path.endsWith('/auth/logout')) return {status:204};
    if (req.path.endsWith('/me')) return {body:{status:log.status}};
    if (req.path.endsWith('/comments')) return {body:{items:[{commentId:'x',body:'3 栋 102 室'}]}};
    if (req.path.endsWith('/' + id)) {
      if (log.denied) throw Object.assign(Error('帖子已下架'), {status:404});
      return {body:log.post};
    }
    if (req.path.endsWith('/first?variant=thumbnail')) return {body:log.thumbnail};
    if (req.path.endsWith('/second?variant=thumbnail')) return {body:'data:image/jpeg;base64,BAUG'};
    throw Error('unexpected request ' + req.path);
  });
  t.after(() => {
    java.reset(); config.env = previous;
    delete require.cache[ui]; delete global.wx; delete global.Page;
  });
  return log;
}

test('详情按钮和菜单都转发 5:4 的首图临时文件，不外发私密字段或额外请求原图', async t => {
  const log = host(t);
  await java.loginDev();
  const view = page('detail', {id});
  assert.deepEqual(view.onShareAppMessage(), invite);
  await view.onShow();
  assert.equal(view.data.canShare, true);
  assert.equal(view.data.sharePending, true);
  assert.deepEqual(view.onShareAppMessage(), {title:'邻里集 · 闲置转让',path,imageUrl:logo});
  view.onReady();
  view.onReady();
  await settle();
  assert.equal(log.writes.length, 1);
  assert.equal(log.writes[0].data, 'AQID');
  assert.equal(log.writes[0].encoding, 'base64');
  assert.deepEqual(log.drawings, [[(500-320*400/180)/2, 0, 320*(400/180), 400]]);
  const [output] = log.exports;
  assert.deepEqual([output.destWidth,output.destHeight,output.fileType], [500,400,'jpg']);
  output.success({tempFilePath:'wxfile://tmp-cover.jpg'});
  await settle();
  assert.equal(view.data.sharePending, false);
  for (const from of ['button','menu']) {
    assert.deepEqual(view.onShareAppMessage({from}), {title:'邻里集 · 闲置转让',path,imageUrl:'wxfile://tmp-cover.jpg'});
  }
  view.onHide();
  assert.equal(view.data.shareCover, '');
  assert.deepEqual(view.onShareAppMessage(), invite);
  assert.deepEqual(log.removed, [log.writes[0].filePath]);
  assert.equal(log.calls.length, 5);
  assert.equal(log.calls.some(request => request.includes('original')), false);
});

test('转发按钮最多等待 1.5 秒，右上角菜单立即可用，超时回落后迟到导出不能换图', async t => {
  const log = host(t);
  await java.loginDev();
  const view = page('detail', {id});
  let expire;
  t.mock.method(global, 'setTimeout', (fn, ms) => {
    assert.equal(ms, 1500);
    expire = fn;
    return 1;
  });
  view.onReady();
  await view.onShow();
  await settle();
  assert.equal(view.data.sharePending,true);
  assert.equal(view.onShareAppMessage({from:'menu'}).imageUrl,logo);
  expire();
  assert.equal(view.data.sharePending,false);
  assert.equal(view.data.canShare,true);
  log.exports[0].success({tempFilePath:'wxfile://tmp-late.jpg'});
  await settle();
  assert.equal(view.onShareAppMessage({from:'button'}).imageUrl,logo);
  assert.equal(view.data.shareCover,'');
});

test('先就绪后加载同样可用，云端详情缩略图不额外取原图', async t => {
  const log = host(t, true);
  const cloudId = 'b'.repeat(32);
  global.wx.cloud = {callFunction: async ({data}) => {
    assert.equal(data.action,'detail');
    return {result:{ok:true,data:{items:[],post:{id:cloudId,category:'sams',status:'open',thumbnails:['AQID']}}}};
  }};
  const view = page('detail', {id:cloudId});
  view.onReady();
  await view.onShow();
  await settle();
  log.exports[0].success({tempFilePath:'wxfile://tmp-cloud.jpg'});
  await settle();
  assert.deepEqual(view.onShareAppMessage(), {
    title:'邻里集 · 邻里拼单', imageUrl:'wxfile://tmp-cloud.jpg', path:'/pages/detail/index?id=' + cloudId
  });
});

test('无首图、错误格式、解码失败和导出失败均使用安全封面，保持可读帖子的路径', async t => {
  const log = host(t);
  await java.loginDev();
  const view = page('detail', {id});
  view.onReady();
  const fallback = {title:'邻里集 · 闲置转让',path,imageUrl:logo};
  const photos = log.post.photos;
  log.post.photos = [];
  await view.onShow();
  assert.equal(view.data.sharePending, false);
  assert.deepEqual(view.onShareAppMessage(), fallback);
  log.post.photos = photos;
  for (const value of ['', 'https://private.example.test/?access_token=secret', 'data:text/plain;base64,AQID']) {
    log.thumbnail = value;
    await view.onShow();
    await settle();
    assert.deepEqual(view.onShareAppMessage(), fallback);
  }
  assert.equal(log.writes.length,0);
  log.thumbnail = 'data:image/png;base64,AQID';
  log.badImage = true;
  await view.refresh();
  await settle();
  assert.deepEqual(view.onShareAppMessage(), fallback);
  log.badImage = false;
  await view.refresh();
  await settle();
  log.exports[0].fail();
  await settle();
  assert.deepEqual(log.removed, log.writes.map(write => write.filePath));
  assert.equal(view.data.sharePending, false);
  assert.deepEqual(view.onShareAppMessage(), fallback);
});

test('迟到的图片不能覆盖新图，下架、切走、切换账号立即停用旧卡片', async t => {
  const log = host(t);
  await java.loginDev();
  const view = page('detail', {id});
  view.onReady();
  await view.onShow();
  await settle();
  await view.refresh();
  await settle();
  log.exports[1].success({tempFilePath:'wxfile://tmp-new.jpg'});
  log.exports[0].success({tempFilePath:'wxfile://tmp-old.jpg'});
  await settle();
  assert.equal(view.onShareAppMessage().imageUrl,'wxfile://tmp-new.jpg');
  log.denied = true;
  await view.refresh();
  assert.deepEqual(view.onShareAppMessage(), invite);
  log.denied = false;
  await view.onShow();
  await settle();
  view.onHide();
  log.exports[2].success({tempFilePath:'wxfile://tmp-late.jpg'});
  await settle();
  assert.equal(view.data.shareCover, '');
  await view.onShow();
  await settle();
  log.exports[3].success({tempFilePath:'wxfile://tmp-authorized.jpg'});
  await settle();
  java.reset();
  assert.deepEqual(view.onShareAppMessage(), invite);
});

test('已截止、非当前或下架的帖子不能生成分享封面或详情链接', async t => {
  const log = host(t);
  await java.loginDev();
  const view = page('detail', {id});
  view.onReady();
  const original = log.post;
  for (const fields of [{state:'closed'}, {state:'hidden'}, {postId:'other'}, {cutoffAt:'2000-01-01T00:00:00Z'}]) {
    log.post = {...original,...fields};
    await view.onShow();
    assert.equal(view.data.canShare,false);
    assert.deepEqual(view.onShareAppMessage(),invite);
  }
  assert.equal(log.writes.length,0);
});

test('首次点开分享需主动登录，只有获批住户会回到原帖，不接受任意跳转地址', async t => {
  const log = host(t);
  await page('detail', {id}).onShow();
  assert.deepEqual(log.calls,[]);
  assert.deepEqual(log.routes, ['/pages/login/index?source=invite&postId=' + id]);
  const params = {source:'invite', postId:id};
  await page('login', params).dev();
  assert.equal(log.routes.at(-1),path);
  log.status = 'pending';
  await page('login', params).onShow();
  assert.equal(log.routes.at(-1),'/pages/resident/index?source=invite&postId=' + id);
  const resident = page('resident', params);
  await resident.onShow();
  assert.equal(resident.data.status, 'pending');
  assert.equal(log.calls.some(request => request.includes('/posts/')), false);
  log.status = 'approved';
  await resident.refresh();
  assert.equal(log.routes.at(-1),path);
  assert.equal(log.calls.some(request => request.includes('/posts/')), false);
  log.denied = true;
  const detail = page('detail', {id});
  await detail.onShow();
  assert.equal(detail.data.post, null);
  assert.deepEqual(detail.onShareAppMessage(), invite);
  await page('login', {...params, postId:id + '&token=private'}).onShow();
  assert.equal(log.routes.at(-1),'/pages/board/index?source=invite');
});

test('分享详情同账号往返保留未发留言，换号时清空门牌、输入和原账号重试键', async t => {
  const log = host(t);
  log.post.photos = [];
  await java.loginDev();
  const view = page('detail', {id});
  await view.onShow();
  const form = {draft:'可以明天上门取吗', building:'三栋', room:'109', anonymous:true};
  view.setData(form);
  view.commentKey = 'comment-one';
  view.manualKey = 'draft-one';
  view.onHide();
  await view.onShow();
  assert.equal(view.data.draft, form.draft);
  view.onHide();
  await java.logout();
  await java.loginDev();
  await view.onShow();
  assert.equal(view.data.post.id, id);
  assert.equal(view.data.draft + view.data.building + view.data.room, '');
  assert.equal(view.data.anonymous, false);
  assert.ok(!view.commentKey && !view.manualKey);
});

test('申请页不继承上个账号的分享目标，也不接受拼接路径', async t => {
  const log = host(t);
  log.status = 'pending';
  await java.loginDev();
  const resident = page('resident', {source:'invite', postId:id});
  await resident.onShow();
  resident.onHide();
  await java.logout();
  await java.loginDev();
  log.status = 'approved';
  t.mock.method(java, 'listOffers', async () => ({items:[]}));
  await resident.onShow();
  for (const params of [{source:'direct',postId:id}, {source:'invite',postId:id + '&other=1'}])
    await page('resident', params).onShow();
  assert.deepEqual(log.routes, []);
  assert.equal(log.calls.some(request => request.includes('/posts/')), false);
});

test('切换大图后旧请求返回撤权，收起当前图片、分享卡片和留言', async t => {
  host(t);
  await java.loginDev();
  const view = page('detail', {id});
  await view.onShow();
  let reject;
  t.mock.method(require('../miniprogram/resident-board'), 'photo', async photo => {
    if (photo === 'first') return new Promise((_, fail) => { reject = fail; });
    return 'data:image/jpeg;base64,BAUG';
  });
  view.setData({gallery:true, draft:'留言'});
  const old = view.loadPhoto(0);
  view.changePhoto({detail:{current:1}});
  await settle();
  assert.ok(view.data.fullSrc);
  reject(Object.assign(Error('住户资格已撤销'), {status:403}));
  await old;
  assert.equal(view.data.gallery, false);
  assert.equal(view.data.post, null);
  assert.equal(view.data.fullSrc + view.data.draft, '');
  assert.deepEqual(view.onShareAppMessage(), invite);
});

async function mealDetail(t) {
  const log = host(t);
  const offer = {offerId:'offer-1', slots:['lunch'], remainingQty:2, unitPriceFen:1600,
    cutoffAt:'2099-12-12T10:00:00+08:00',serviceDate:'2099-12-12',termsVersion:1};
  log.post = {...log.post,category:'meal',photos:[],offer,cutoffAt:offer.cutoffAt};
  t.mock.method(java, 'getMe', async () => ({status:'approved',allowedActions:['drafts.create']}));
  await java.loginDev();
  const view = page('detail', {id});
  await view.onShow();
  wx.showToast = () => {};
  wx.navigateTo = options => log.routes.push(options);
  return {view, log, offer};
}

test('分享餐帖进入核对页，导航失败沿用重试键，成功返回后再订同款必须是新草稿', async t => {
  const {view, log, offer} = await mealDetail(t);
  const keys = [];
  t.mock.method(java, 'createDraft', async (request, key) => {
    keys.push(key);
    return {...offer,...request, draftId:key, totalFen:1600, expiresAt:offer.cutoffAt};
  });
  const model = require('../miniprogram/chat-model');
  await view.bookManual();
  log.routes[0].fail?.();
  assert.equal(model.consume(), null);
  await view.bookManual();
  assert.equal(keys[0],keys[1]);
  await view.bookManual();
  assert.equal(log.routes.length, 2);
  log.routes[1].success?.();
  assert.equal(model.consume().draft.draftId, keys[0]);
  view.onHide();
  await view.onShow();
  await view.bookManual();
  assert.equal(keys.length, 3);
  assert.notEqual(keys[2],keys[0]);
});

test('餐帖按钮留在页面上跨过截单时间时，不再提交手动预订', async t => {
  const {view, log, offer} = await mealDetail(t);
  t.mock.method(Date, 'now', () => Date.parse(offer.cutoffAt));
  const draft = t.mock.method(java, 'createDraft', async () => ({}));
  await view.bookManual();
  assert.equal(draft.mock.callCount(), 0);
  assert.deepEqual(log.routes, []);
  assert.deepEqual(view.onShareAppMessage(), invite);
  assert.equal(view.data.canBook, false);
  await view.refresh();
  assert.equal(view.data.post.status, 'expired');
  assert.equal(view.data.canBook, false);
});

test('不将错餐、错份数或已过期的旧草稿传给核对页', async t => {
  const {view, log, offer} = await mealDetail(t);
  let response;
  t.mock.method(java, 'createDraft', async request => ({...offer,...request,draftId:'old',totalFen:1600,
    expiresAt:offer.cutoffAt,...response}));
  for (response of [{offerId:'another'}, {slot:'dinner'}, {qty:2}, {totalFen:100}, {termsVersion:0},
                    {serviceDate:'2099-12-11'}, {expiresAt:'2000-01-01T00:00:00Z'}]) {
    await view.refresh();
    await view.bookManual();
    assert.deepEqual(log.routes, []);
    assert.equal(require('../miniprogram/chat-model').consume(), null);
    assert.ok(view.data.serviceError);
  }
});
