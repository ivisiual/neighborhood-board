const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const { service } = require('../cloudfunctions/board/service');
const { reminders, wechatSender } = require('../cloudfunctions/board/reminders');

test('微信编译器能为每个已注册页面读取同名配置和模板', () => {
  const root = path.resolve(__dirname, '../miniprogram');
  const { pages } = JSON.parse(fs.readFileSync(path.join(root, 'app.json'), 'utf8'));
  for (const page of pages) {
    JSON.parse(fs.readFileSync(path.join(root, page + '.json'), 'utf8'));
    assert.ok(fs.existsSync(path.join(root, page + '.wxml')));
  }
});

test('无云环境的开发者工具可从入区页查看示例；真机和已配置环境使用正常认证', async t => {
  const demoConfig = require('../miniprogram/config');
  const oldDemo = demoConfig.offlineDemo;
  demoConfig.offlineDemo = true;
  t.after(() => { demoConfig.offlineDemo = oldDemo; });
  const config = require('../miniprogram/config');
  const env = config.env;
  const screens = ['gate', 'board', 'detail', 'compose', 'admin'].map(name => require.resolve('../miniprogram/pages/' + name + '/index'));
  let page, route;
  let platform = 'devtools';
  const storage = new Map();
  const navigate = ({ url }) => { route = url; };
  const event = dataset => ({ currentTarget: { dataset } });
  global.wx = { getDeviceInfo: () => ({ platform }), navigateTo: navigate, redirectTo: navigate,
    navigateBack: () => { route = 'back'; }, pageScrollTo() {}, showModal: ({ success }) => success({ confirm: true }),
    getStorageSync: key => storage.get(key) || '', setStorageSync: (key, value) => storage.set(key, value),
    showToast() {} };
  global.Page = options => {
    page = { ...options, data: structuredClone(options.data), setData(patch) { Object.assign(this.data, patch); } };
  };
  const load = index => {
    delete require.cache[screens[index]];
    require(screens[index]);
    return page;
  };
  try {
    config.env = '';
    const gate = load(0);
    await gate.onShow();
    assert.equal(gate.data.status, 'sample');
    gate.preview(); assert.equal(route, '/pages/board/index?sample=1');
    const board = load(1);
    board.onLoad({ sample: '1' }); await board.reload();
    assert.equal(board.data.items.length, 3);
    board.setData({ category: 'meal' }); await board.reload();
    assert.equal(board.data.items.length, 1);
    board.open({ currentTarget: { dataset: { id: board.data.items[0].id } } });
    assert.equal(route, '/pages/detail/index?id=sample-meal&sample=1');
    const detail = load(2);
    detail.onLoad({ sample: '1', id: 'sample-meal' }); await detail.refresh();
    assert.equal(detail.data.post.categoryName, '邻里餐食 · 午餐、晚餐');
    detail.setData({ draft: '   ' });
    await detail.send(); assert.equal(storage.size, 0);
    detail.setData({ draft: ' 可以留一份吗？ ', building: ' 3 栋 ', room: ' 0801 ', anonymous: true });
    await Promise.all([detail.send(), detail.send()]);
    assert.equal(detail.data.items.length, 1);
    assert.equal(detail.data.draft, ''); assert.equal(detail.data.room, '');
    const reopened = load(2);
    reopened.onLoad({ sample: '1', id: 'sample-meal' }); await reopened.refresh();
    const [comment] = reopened.data.items;
    assert.deepEqual([comment.body, comment.building, comment.room, comment.anonymous],
      ['可以留一份吗？', '3 栋', '0801', true]);
    reopened.onLoad({ sample: '1', id: 'sample-idle' }); await reopened.refresh();
    assert.equal(reopened.data.items.length, 0);
    await reopened.pin(); assert.equal(reopened.data.post.pinned, true);
    board.setData({ category: '' }); await board.reload();
    assert.equal(board.data.items[0].id, 'sample-idle');
    await reopened.pin(); assert.equal(reopened.data.post.pinned, false);
    reopened.setData({ draft: '周末能看实物吗？' }); await reopened.send();
    assert.equal(reopened.data.items[0].anonymous, false);
    assert.equal(reopened.data.items[0].building, '');
    board.compose(); assert.equal(route, '/pages/compose/index?sample=1');
    const compose = load(3);
    compose.onLoad({sample:'1'});
    await compose.onShow(); assert.equal(compose.data.ready, true); assert.equal(compose.data.sample, true);
    compose.choose({ currentTarget: { dataset: { i: 1 } } });
    compose.chooseMeal({ currentTarget: { dataset: { value: 'dinner' } } });
    assert.equal(compose.data.category, 'meal'); assert.ok(compose.data.lunch && compose.data.dinner);
    await compose.submit();
    assert.match(compose.data.fieldErrors.title, /请填写标题/);
    assert.match(compose.data.fieldErrors.body, /请填写详情/);
    assert.equal(route, '/pages/compose/index?sample=1');
    compose.setData({ title: '试发双时段餐食', body: '北门取餐', day: '2099-01-01', endDay: '2099-01-01', time: '09:00' });
    await compose.submit();
    assert.match(route, /id=local-.+&sample=1$/);
    const id = route.split('id=')[1].split('&')[0];
    await board.section(event({ tab: 'mine' }));
    assert.equal(board.data.admitted, true);
    assert.deepEqual(board.data.items.map(p => p.id), [id]);
    detail.onLoad({ id, sample: '1' }); await detail.refresh();
    assert.equal(detail.data.post.categoryName, '邻里餐食 · 午餐、晚餐');
    await detail.moderate(event({ action: 'close' }));
    assert.equal(detail.data.post.status, 'closed');
    await board.section(event({ tab: 'home' }));
    assert.equal(board.data.items.length, 3);
    board.manage(); assert.equal(route, '/pages/admin/index?sample=1');
    const admin = load(4);
    admin.onLoad({ sample: '1' }); await admin.refresh();
    assert.equal(admin.data.admitted, true);
    const [first, second] = admin.data.items;
    await admin.review(event({ ...first, status: 'approved' }));
    await admin.review(event({ ...second, status: 'rejected' }));
    assert.equal(admin.data.items.length, 0);
    await admin.tab(event({ status: 'approved' }));
    assert.ok(admin.data.items.some(m => m.id === first.id));
    assert.equal(admin.data.role, 'super');
    await admin.setAdmin(event({ ...first, role: 'admin' }));
    assert.equal(admin.data.items.find(m => m.id === first.id).admin, true);
    await admin.setAdmin(event({ ...first, role: 'resident' }));
    await admin.review(event({ ...first, status: 'blocked' }));
    assert.ok(!admin.data.items.some(m => m.id === first.id));
    await admin.tab(event({ status: 'stats' }));
    assert.deepEqual(admin.data.metrics, { pending: 0, approvedMembers: 1, activePosts: 3, visiblePosts: 4, inviteMembers: 0 });
    board.route = 'pages/board/index';
    global.getCurrentPages = () => [board, admin];
    admin.section(event({ tab: 'mine' }));
    assert.equal(route, 'back');
    await board.reload();
    assert.equal(board.data.mine, true); assert.equal(board.data.items[0].status, 'closed');
    global.getCurrentPages = () => [admin];
    admin.section(event({ tab: 'home' })); assert.equal(route, '/pages/board/index?tab=home&sample=1');
    platform = 'ios';
    await compose.onShow(); assert.equal(compose.data.sample, false); assert.equal(compose.data.ready, false);
    board.onLoad({ sample: '1' }); assert.equal(board.data.sample, false);
    admin.onLoad({ sample: '1' }); await admin.refresh();
    assert.equal(admin.data.admitted, false); assert.equal(admin.data.items.length, 0);
    platform = 'devtools'; config.env = 'configured';
    detail.onLoad({ sample: '1', id: 'sample-meal' }); assert.equal(detail.data.sample, false);
  } finally {
    config.env = env;
    screens.forEach(screen => delete require.cache[screen]);
    delete require.cache[require.resolve('../miniprogram/ui')];
    delete global.Page;
    delete global.wx;
    delete global.getCurrentPages;
  }
});

test('示例发布按帖子保存九张图，存储失败可重试且不会出现半条帖子', t => {
  const demoConfig = require('../miniprogram/config');
  const oldDemo = demoConfig.offlineDemo;
  demoConfig.offlineDemo = true;
  t.after(() => { demoConfig.offlineDemo = oldDemo; });
  const sample = require('../miniprogram/samples');
  const data = new Map();
  let failOnIndex = true;
  global.wx = { getDeviceInfo: () => ({ platform: 'devtools' }), getStorageSync: k => data.get(k),
    removeStorageSync: k => data.delete(k), setStorageSync(k, v) {
      if (failOnIndex && k === 'linliji.sample.owned') throw new Error('quota');
      data.set(k, v);
    } };
  try {
    const draft = { title: '图册', body: '邻居自取', price: '', category: 'idle' };
    const photos = Array.from({ length: 9 }, (_, i) => ({ image: 'full' + i, thumb: 'thumb' + i }));
    assert.throws(() => sample.publish(draft, 'album', photos), /未能保存/);
    assert.equal(data.size, 0);
    failOnIndex = false;
    const { id } = sample.publish(draft, 'album', photos);
    assert.deepEqual(sample.publish(draft, 'album', photos), { id });
    const mine = sample.feed({ mine: true }).items;
    assert.deepEqual(mine.map(p => [p.id, p.photoCount, p.cover]), [[id, 9, 'thumb0']]);
    assert.equal(mine[0].thumbnails, undefined);
    assert.deepEqual(sample.detail(id).post.thumbnails, photos.map(p => p.thumb));
    assert.deepEqual(sample.viewPhoto(id, 8), { image: 'full8' });
    assert.throws(() => sample.viewPhoto(id, 9), /不存在/);
    sample.closePost(id);
    assert.throws(() => sample.addComment(id, { body: '迟到的留言' }, 'late'), /帖子已结束/);
    global.wx.getDeviceInfo = () => ({ platform: 'ios' });
    assert.throws(() => sample.viewPhoto(id, 0), /本地示例/);
    assert.throws(() => sample.review('demo-man', 'blocked'), /本地示例/);
  } finally { delete global.wx; }
});
function setup({ send, deferred = false, recordEvent } = {}) {
  const tables = { members: new Map(), posts: new Map(), comments: new Map(), postPhotos: new Map() };
  let now = Date.parse('2026-11-19T08:00:00+08:00');
  let queue = Promise.resolve();
  const store = {
    get: (name, id) => tables[name].get(id),
    put: (name, id, data) => tables[name].set(id, { ...data, _id: id }),
    update: (name, id, data) => Object.assign(tables[name].get(id), data),
    count(name, filters) { return this.list(name, filters, '', '_id', Infinity).length; },
    list(name, filters, cursor, key, size) {
      return [...tables[name].values()].filter(row => Object.entries(filters).every(([k, v]) => {
        if (k === 'commentReader') return row.visible === true || row.anonymousVisible === true || (row.privateVisible === true && (v === null || row.owner === v));
        if (k === 'afterNow') return row.expiresAt > v;
        return Array.isArray(v) ? v.includes(row[k]) : row[k] === v;
      })
        && (!cursor || row[key] < cursor)).sort((a, b) => a[key] < b[key] ? 1 : -1).slice(0, size);
    },
    transaction(work) {
      const result = queue.then(() => work(store));
      queue = result.catch(() => { });
      return result;
    }
  };
  const templateId = send ? 'test-template' : '';
  const worker = reminders(store, { admins: new Set(['admin']), clock: () => now, send, templateId });
  const call = service(store, { admins: ['admin'], superAdmins: ['super'], clock: () => now, templateId, recordEvent,
    deliver: deferred ? async () => {} : worker.deliver });
  async function approve(id) {
    await call(id, 'apply', { name: '邻居' + id, building: '三栋' });
    await call('admin', 'review', { id, status: 'approved' });
  }
  const draft = { category: 'idle', title: '儿童滑板车', body: '九成新，北门交接', price: '0', key: 'example-key' };
  return { call, approve, draft, now, worker, tables, templateId, advance: ms => { now += ms; } };
}
test('住户身份状态和管理员授权', async () => {
  const { call, approve } = setup();
  assert.equal((await call('a', 'session')).status, 'new');
  await assert.rejects(call('a', 'feed', { admin: true }), /审核/);
  await call('a', 'apply', { name: '小林', building: '三栋', status: 'approved' });
  assert.equal((await call('a', 'session')).status, 'pending');
  await assert.rejects(call('a', 'review', { id: 'a', status: 'approved' }), /审核/);
  assert.equal((await call('admin', 'members', { status: 'pending' })).items.length, 1);
  await call('admin', 'review', { id: 'a', status: 'rejected' });
  await approve('a');
  await assert.rejects(call('a', 'members', { status: 'approved' }), /管理员/);
  await call('admin', 'review', { id: 'a', status: 'blocked' });
  await assert.rejects(call('a', 'apply', { name: '小林', building: '三栋' }), /无法重复申请/);
});
test('入区、发布、公开留言、作者回应和结束', async () => {
  const { call, approve, draft } = setup();
  await approve('a');
  await approve('b');
  const { id } = await call('a', 'publish', draft);
  await assert.rejects(call('guest', 'detail', { id }), /审核/);
  const feed = await call('b', 'feed');
  assert.equal(feed.items[0].id, id);
  assert.equal(feed.items[0].price, '0');
  await call('b', 'comment', { id, body: '明天可以来拿吗？', key: 'reader-key' });
  await call('a', 'comment', { id, body: '可以，明天下午见', key: 'author-key' });
  const detail = await call('b', 'detail', { id });
  assert.equal(detail.items.length, 2);
  assert.equal(detail.items.filter(c => c.isAuthor).length, 1);
  await assert.rejects(call('b', 'close', { id }), /自己的帖子/);
  await call('a', 'close', { id });
  assert.equal((await call('a', 'feed')).items.length, 0);
  assert.equal((await call('a', 'feed', { mine: true })).items[0].status, 'closed');
  assert.equal((await call('b', 'detail', { id })).items.length, 2);
  await assert.rejects(call('b', 'comment', { id, body: '你好', key: 'other-key' }), /已结束/);
});
test('同一次发布、留言在并发重试后只产生一条', async () => {
  const { call, approve, draft } = setup();
  await approve('a');
  const [first, second] = await Promise.all([call('a', 'publish', draft), call('a', 'publish', draft)]);
  assert.equal(first.id, second.id);
  assert.equal((await call('a', 'feed')).items.length, 1);
  const input = { id: first.id, body: '试一下', key: 'retry-key' };
  await Promise.all([call('a', 'comment', input), call('a', 'comment', input)]);
  assert.equal((await call('a', 'detail', first)).items.length, 1);
});
test('午餐、晚餐和山姆拼单到点关闭', async () => {
  const { call, approve, draft, now, advance } = setup();
  await approve('a');
  for (const category of ['lunch', 'dinner', 'sams']) {
    const post = { ...draft, category, key: 'post-key-' + category, day: '2026-11-19', expiresAt: now + 60000 };
    const { id } = await call('a', 'publish', post);
    assert.equal((await call('a', 'feed', { category })).items[0].id, id);
  }
  advance(60000);
  assert.equal((await call('a', 'feed')).items.length, 0);
  for (const p of (await call('a', 'feed', { mine: true })).items) {
    assert.equal(p.status, 'expired');
    await assert.rejects(call('a', 'comment', { id: p.id, body: '还在吗', key: 'late-comment' }), /已结束/);
  }
});
test('下架、留言移除和住户撤权对后续访问生效', async () => {
  const { call, approve, draft } = setup();
  await approve('a');
  await approve('b');
  const { id } = await call('a', 'publish', draft);
  const c = await call('b', 'comment', { id, key: 'message-key', body: '想要' });
  await assert.rejects(call('b', 'hide', { id }), /仅管理员/);
  await call('admin', 'removeComment', { id, commentId: c.id });
  assert.equal((await call('a', 'detail', { id })).items.length, 0);
  await call('admin', 'review', { id: 'b', status: 'blocked' });
  await assert.rejects(call('b', 'detail', { id }), /审核/);
  await call('admin', 'hide', { id });
  await assert.rejects(call('a', 'detail', { id }), /已下架/);
  assert.equal((await call('a', 'feed', { mine: true })).items.length, 0);
});
test('拒绝无效日期、过期截单与无效金额', async () => {
  const { call, approve, draft, now } = setup();
  await approve('a');
  for (const extras of [{ category: 'lunch', day: '2026-02-31', expiresAt: now + 1 },
    { category: 'dinner', day: '2026-11-18', expiresAt: now + 1 }, { category: 'sams', expiresAt: now }, { price: '-2' }]) {
    await assert.rejects(call('a', 'publish', { ...draft, ...extras }), e => e.code === 'INVALID');
  }
});
test('同毫秒发布的帖子按游标翻页无遗漏', async () => {
  const { call, approve, draft } = setup();
  await approve('a');
  for (let i = 0; i < 25; i++)
    await call('a', 'publish', { ...draft, key: 'listing-' + i });
  const first = await call('a', 'feed');
  const second = await call('a', 'feed', { cursor: first.next });
  assert.equal(first.items.length, 20);
  assert.equal(second.next, '');
  assert.equal(new Set([...first.items, ...second.items].map(p => p.id)).size, 25);
});
test('五个页面通过微信接口替身走完申请、批准、发帖和留言', async () => {
  const { call } = setup();
  const config = require('../miniprogram/config');
  const originalEnv = config.env;
  config.env = 'local-test';
  let user = 'resident';
  let route = '';
  const navigate = ({ url }) => { route = url; };
  global.wx = {
    cloud: { async callFunction({ data }) {
        return { result: { ok: true, data: await call(user, data.action, data.data) } };
      } },
    reLaunch: navigate, redirectTo: navigate, navigateTo: navigate,
    showModal: ({ success }) => success({ confirm: true }), showToast: () => { }
  };
  function page(name) {
    let instance;
    global.Page = definition => {
      instance = { ...definition, data: structuredClone(definition.data),
        setData(patch) { Object.assign(this.data, patch); } };
    };
    require('../miniprogram/pages/' + name + '/index');
    return instance;
  }
  try {
    const gate = page('gate');
    await gate.refresh();
    assert.equal(gate.data.status, 'new');
    gate.setData({ name: '小林', building: '3 栋' });
    await gate.apply();
    assert.equal(gate.data.status, 'pending');
    user = 'admin';
    const admin = page('admin');
    await admin.load(false);
    assert.equal(admin.data.items[0].id, 'resident');
    await admin.review({ currentTarget: { dataset: { id: 'resident', name: '小林', status: 'approved' } } });
    assert.equal(admin.data.items.length, 0);
    user = 'resident';
    await gate.refresh();
    assert.match(route, /pages\/board/);
    const board = page('board');
    await board.reload();
    const compose = page('compose');
    await compose.onShow();
    compose.setData({ title: '二手置物架', body: '周六取', price: '10' });
    await compose.submit();
    assert.match(route, /pages\/detail/);
    const id = route.split('id=')[1];
    const detail = page('detail');
    detail.onLoad({ id });
    await detail.refresh();
    assert.equal(detail.data.post.title, '二手置物架');
    detail.setData({ draft: '周六下午在家' });
    await detail.send();
    assert.equal(detail.data.items[0].body, '周六下午在家');
    assert.equal(detail.data.draft, '');
    await board.reload();
    assert.equal(board.data.items[0].priceLabel, '¥10 / 件');
    await detail.moderate({ currentTarget: { dataset: { action: 'close' } } });
    assert.equal(detail.data.post.status, 'closed');
    await board.reload();
    assert.equal(board.data.items.length, 0);
  } finally {
    config.env = originalEnv;
    delete global.wx;
    delete global.Page;
    delete require.cache[require.resolve('../miniprogram/ui')];
  }
});

test('三个入口包含原有午餐和晚餐，餐别仍可辨认', async () => {
  const { call, approve, draft, now } = setup();
  const { categories, decorate } = require('../miniprogram/ui');
  assert.deepEqual(categories.map(c => c.id), ['idle', 'meal', 'sams']);
  await approve('a');
  for (const category of ['lunch', 'dinner', 'sams'])
    await call('a', 'publish', { ...draft, category, key: 'old-post-' + category, day:'2026-11-19', expiresAt:now+1000 });
  const feed = await call('a', 'feed', {category:'meal'});
  assert.deepEqual(feed.items.map(p => decorate(p).categoryName).sort(), ['邻里餐食 · 午餐','邻里餐食 · 晚餐']);
});

test('每帖自选提醒，一次授权最多发送一次，作者能再次订阅或关闭', async () => {
  const sent = [];
  const { call, approve, draft, templateId } = setup({send: async job => sent.push(job)});
  await approve('author'); await approve('reader');
  const {id} = await call('author', 'publish', draft);
  const leave = key => call('reader', 'comment', {id,key,body:'想了解'});
  const setting = (enabled,key) => call('author','setReminder',{id,enabled,templateId,key});
  await leave('default-off');
  await assert.rejects(call('reader','setReminder',{id,enabled:true,templateId,key:'wronguser'}),/仅发布者/);
  await setting(true,'subscribe-1');
  await call('author','comment',{id,key:'author-self',body:'补充说明'});
  assert.equal(sent.length,0);
  await Promise.all([leave('message-1'),leave('message-1'),leave('message-2')]);
  assert.deepEqual(sent.map(j=>[j.owner,j.postId]),[['author',id]]);
  await setting(true,'subscribe-1'); // replaying the same request cannot re-arm it
  assert.equal((await call('author','detail',{id})).post.reminderOn,false);
  await setting(true,'subscribe-2'); await setting(false,'');
  await leave('message-3'); assert.equal(sent.length,1);
  await setting(true,'subscribe-3'); await leave('message-4');
  assert.equal(sent.length,2);
});

test('关闭提醒、撤销资格、下架和移除留言会取消待发通知', async () => {
  for(const action of ['setReminder','review','hide','removeComment','close']) {
    const sent=[];
    const {call,draft,approve,worker,templateId}=setup({send:async j=>sent.push(j),deferred:true});
    await approve('author'); await approve('reader');
    const {id}=await call('author','publish',{...draft,templateId});
    const comment=await call('reader','comment',{id,key:'worker-test',body:'想要'});
    if(action==='review') await call('admin',action,{id:'author',status:'blocked'});
    else await call(['setReminder','close'].includes(action)?'author':'admin',action,{id,enabled:false,commentId:comment.id});
    await worker.sweep();
    assert.equal(sent.length,0,action);
  }
});

test('微信拒绝投递时保留留言并防止重复投递', async () => {
  let attempts=0;
  const {call,approve,draft,templateId,worker,tables}=setup({send:async()=>{attempts++;throw Object.assign(new Error(),{code:43101})},deferred:true});
  await approve('author'); await approve('reader');
  const {id}=await call('author','publish',{...draft,templateId});
  const {id:commentId}=await call('reader','comment',{id,key:'send-test',body:'了解一下'});
  await worker.sweep();await worker.sweep();
  assert.equal(attempts,1);
  assert.equal(tables.comments.get(commentId).noticeState,'failed');
  assert.equal((await call('author','detail',{id})).items.length,1);
});

test('模板映射使用运营方的字段，并打开对应详情', async () => {
  let payload;
  const openapi={subscribeMessage:{send:async body=>{payload=body;return {errCode:0}}}};
  assert.equal(wechatSender(openapi,{}).send,undefined);
  const sender=wechatSender(openapi,{COMMENT_TEMPLATE_ID:'tmpl',COMMENT_TEMPLATE_FIELDS:'{"thing3":"event","time2":"time"}'});
  await sender.send({owner:'author',postId:'post123',createdAt:Date.parse('2026-11-19T02:30Z')});
  assert.equal(payload.templateId,'tmpl');
  assert.equal(payload.touser,'author');
  assert.equal(payload.page,'pages/detail/index?id=post123');
  assert.equal(payload.data.time2.value,'2026-11-19 10:30');
});

test('只有接受指定模板才开启提醒', async () => {
  const {requestReminder}=require('../miniprogram/ui');
  try {
    global.wx={requestSubscribeMessage:({tmplIds,success})=>success({[tmplIds[0]]:'reject'})};
    assert.equal(await requestReminder('tmpl'),false);
    global.wx.requestSubscribeMessage=({success})=>success({tmpl:'accept'});
    assert.equal(await requestReminder('tmpl'),true);
  } finally { delete global.wx; }
});

test('留言楼栋与房间号独立选填，缺省不使用入区资料', async () => {
  const { call, approve, draft, tables } = setup();
  await approve('owner'); await approve('resident');
  const { id } = await call('owner', 'publish', draft);
  for (const [index, fields] of [{}, { building: ' 5 栋 ' }, { room: ' 0301 ' }].entries()) {
    const { id: cid } = await call('resident','commentWithPrivacy', { id, key:'address-' + index, body:'请留一份', ...fields });
    const row = tables.comments.get(cid);
    assert.equal(row.building, fields.building?.trim());
    assert.equal(row.room, fields.room?.trim());
    assert.equal(row.anonymous, false);
  }
  for (const fields of [{ anonymous:'false' }, { building: '栋'.repeat(25) }, { room:42 }]) {
    await assert.rejects(call('resident','commentWithPrivacy',{ id, key:'bad-address', body:'测试', ...fields }), e=>e.code==='INVALID');
  }
});

test('旧版私密留言维持原范围，跨帖权限与通知相互独立', async () => {
  const deliveries = [];
  const { call, approve, draft, templateId, tables } = setup({ send: async value => deliveries.push(value) });
  for (const user of ['host','writer','neighbor']) await approve(user);
  const {id} = await call('host','publish',{...draft,templateId});
  await call('neighbor','publish',draft);
  const leave = (anonymous,key,body) => call('writer','commentWithPrivacy',{
    id, anonymous, key, body, building:'7栋', room:'1203'
  });
  const privateRow = await leave(true,'private-note','请帮我留两份');
  assert.equal(tables.comments.get(privateRow.id).visible, false);
  await leave(false,'public-note','今天还有吗');
  for (const viewer of ['host','writer','admin']) {
    const {items} = await call(viewer,'detail',{id});
    assert.equal(items.length,2);
    assert.equal(items.find(c=>c.anonymous).author,'邻居writer');
    assert.ok(items.every(c=>c.building==='7栋' && c.room==='1203'));
  }
  const {items} = await call('neighbor','detail',{id,admin:true,owner:'host'});
  assert.deepEqual(items.map(c=>c.body),['今天还有吗']);
  assert.equal(Object.hasOwn(items[0],'building'),false);
  assert.equal(Object.hasOwn(items[0],'room'),false);
  assert.equal(deliveries.length,1);
  assert.deepEqual(Object.keys(deliveries[0]).sort(),['createdAt','owner','postId']);
  await call('admin','removeComment',{id,commentId:privateRow.id});
  assert.deepEqual((await call('admin','detail',{id})).items.map(c=>c.body),['今天还有吗']);
  await call('admin','review',{id:'host',status:'blocked'});
  await assert.rejects(call('host','detail',{id}),e=>e.code==='MEMBERSHIP');
});

test('旧版私密留言在分页前过滤，保留自己的私密留言', async () => {
  const {call,approve,draft,tables,advance} = setup();
  for (const user of ['host','reader','other']) await approve(user);
  const {id}=await call('host','publish',draft);
  const expected=new Set();
  for (let n=0;n<49;n++) {
    const anonymous = n>=22;
    const user = n===42?'reader':'other';
    const row=await call(user,'commentWithPrivacy',{id,body:'留言'+n,anonymous,key:'page-key-'+n});
    if(n===0) delete tables.comments.get(row.id).anonymous;
    if(!anonymous || user==='reader') expected.add(row.id);
    advance(1);
  }
  const first=await call('reader','detail',{id});
  assert.equal(first.items.length,20);
  const second=await call('reader','detail',{id,cursor:first.next});
  assert.equal(second.next,'');
  assert.deepEqual(new Set(first.items.concat(second.items).map(c=>c.id)),expected);
});

test('匿名正文对获批住户展示，仅本人、该帖帖主和管理员能辨认作者和住址', async () => {
  const sent = [];
  const { call, approve, draft, templateId } = setup({send: async job => sent.push(job)});
  for (const user of ['host', 'resident', 'neighbor']) await approve(user);
  const { id } = await call('host', 'publish', { ...draft, templateId });
  await call('neighbor', 'publish', draft);
  const details = { id, anonymous: true, building: '青竹苑三栋', room: 'A-0612' };
  const note = await call('resident', 'commentWithPublicAlias', {
    ...details, key: 'anon-resident', body: '我想订一份午餐'
  });
  await call('host', 'commentWithPublicAlias', { ...details, key: 'anon-host', body: '已收到' });
  await call('resident', 'commentWithPrivacy', {
    ...details, key: 'named-note', anonymous: false, body: '几点取餐？'
  });
  for (const viewer of ['host', 'resident', 'admin']) {
    const {items} = await call(viewer, 'detail', { id });
    const own = items.find(c => c.id === note.id);
    assert.equal(own.author, '邻居resident');
    assert.equal(own.building, details.building);
    assert.equal(own.room, details.room);
  }
  const {items} = await call('neighbor', 'detail', { id, admin: true, owner: 'host' });
  assert.equal(items.length, 3);
  const masked = items.filter(c => c.anonymous);
  assert.equal(masked.length, 2);
  for (const row of masked) {
    assert.equal(row.author, '匿名住户');
    assert.equal(row.isAuthor, false);
    assert.deepEqual(Object.keys(row).sort(), ['anonymous','author','body','createdAt','id','isAuthor']);
  }
  assert.equal(items.find(c => c.id === note.id).body, '我想订一份午餐');
  assert.equal(items.find(c => !c.anonymous).author, '邻居resident');
  assert.ok(items.every(c => !('building' in c) && !('room' in c)));
  assert.equal(sent.length, 1);
  assert.deepEqual(Object.keys(sent[0]).sort(), ['createdAt','owner','postId']);
  await assert.rejects(call('guest','detail',{id}),e=>e.code==='MEMBERSHIP');
  await call('admin','removeComment',{id,commentId:note.id});
  assert.ok(!(await call('neighbor','detail',{id})).items.some(c=>c.id===note.id));
});

test('翻页同时展示普通和公开匿名留言，旧版私密正文保持原范围', async () => {
  const {call,approve,draft,advance} = setup();
  for (const user of ['host','reader','writer']) await approve(user);
  const {id} = await call('host','publish',draft);
  const expected = new Set();
  for (let i=0;i<48;i++) {
    const anonymous = i%3 !== 0;
    const action = i%3 === 1 ? 'commentWithPublicAlias' : 'commentWithPrivacy';
    const row = await call('writer',action,{id,anonymous,key:'mixed-row-'+i,body:'正文'+i});
    if (!anonymous || action === 'commentWithPublicAlias') expected.add(row.id);
    advance(1);
  }
  const first=await call('reader','detail',{id});
  assert.equal(first.items.length,20);
  const last=await call('reader','detail',{id,cursor:first.next});
  assert.equal(last.next,'');
  const rows=first.items.concat(last.items);
  assert.deepEqual(new Set(rows.map(r=>r.id)),expected);
  assert.ok(rows.every(r=>r.author===(r.anonymous?'匿名住户':'邻居writer')));
});

test('供餐时段单选和双选共存，旧餐单可读，双时段同一时刻截单', async () => {
  const { call, approve, draft, now, advance, tables } = setup();
  await approve('a');
  const input = { ...draft, category: 'meal', day: '2026-11-19', expiresAt: now + 60000 };
  for (const invalid of [[], ['breakfast'], ['lunch', 'lunch'], 'dinner']) {
    await assert.rejects(call('a', 'publishWithMedia', { ...input, mealSlots: invalid }), /供应时段/);
  }
  const both = await call('a', 'publishWithMedia', { ...input, mealSlots: ['dinner', 'lunch'] });
  const old = await call('a', 'publish', { ...input, category: 'lunch', key: 'old-lunch' });
  delete tables.posts.get(old.id).mealSlots;
  const evening = await call('a', 'publishWithMedia', { ...input, mealSlots: ['dinner'], key: 'evening-key' });
  for (const [category, expected] of [['meal', [old.id, evening.id, both.id]], ['lunch', [old.id, both.id]], ['dinner', [evening.id, both.id]]]) {
    const feed = await call('a', 'feed', { category });
    assert.deepEqual(feed.items.map(p => p.id).sort(), expected.sort());
  }
  for (const [id, selected] of [[both.id, ['lunch', 'dinner']], [old.id, ['lunch']], [evening.id, ['dinner']]]) {
    assert.deepEqual((await call('a', 'detail', { id })).post.mealSlots, selected);
  }
  advance(60000);
  assert.equal((await call('a', 'feed', { category: 'meal' })).items.length, 0);
});

const jpegSample = n => Buffer.from([255, 216, 255, 224, n, 255, 217]).toString('base64');
test('发布九张图、更换封面和请求重试，逐张读取只对有权查看原帖的住户开放', async () => {
  const { call, approve, draft, tables } = setup();
  await approve('a'); await approve('b');
  const staged = [];
  for (let n = 0; n < 9; n++) {
    const data = { key: draft.key, photoKey: 'sample-key-' + n, image: jpegSample(n), thumb: jpegSample(n + 10) };
    const { id } = await call('a', 'stagePhoto', data);
    assert.equal((await call('a', 'stagePhoto', data)).id, id);
    staged.push(id);
  }
  await assert.rejects(call('a', 'publishWithMedia', { ...draft, photos: [...staged, 'extra'] }), /9 张/);
  await assert.rejects(call('a', 'publishWithMedia', { ...draft, photos: [staged[0], staged[0]] }), /9 张/);
  const data = { ...draft, photos: staged.slice().reverse() };
  const first = await call('a', 'publishWithMedia', data);
  assert.equal((await call('a', 'publishWithMedia', data)).id, first.id);
  assert.equal(tables.posts.size, 1);
  const feed = (await call('b', 'feed')).items[0];
  assert.equal(feed.photoCount, 9); assert.equal(feed.cover, jpegSample(18));
  assert.equal(feed.photos, undefined); assert.equal(feed.thumbnails, undefined);
  const { post } = await call('b', 'detail', first);
  assert.deepEqual(post.thumbnails, staged.map((_, i) => jpegSample(18 - i)));
  const photo = { ...first, index: 0 };
  assert.equal((await call('b', 'viewPhoto', photo)).image, jpegSample(8));
  await assert.rejects(call('b', 'viewPhoto', { ...first, index: 9 }), /图片不存在/);
  await assert.rejects(call('visitor', 'viewPhoto', photo), /审核/);
  await call('admin', 'review', { id: 'b', status: 'blocked' });
  await assert.rejects(call('b', 'viewPhoto', photo), /审核/);
  await call('admin', 'hide', first);
  await assert.rejects(call('a', 'viewPhoto', photo), /下架/);
});

test('暂存图归属和时效由服务端检查，组合失败保留可用暂存图', async () => {
  const { call, approve, draft, advance, tables } = setup();
  await approve('a'); await approve('b');
  const image = { key: draft.key, photoKey: 'sample-key', image: jpegSample(0), thumb: jpegSample(1) };
  await assert.rejects(call('visitor', 'stagePhoto', image), /审核/);
  await assert.rejects(call('a', 'stagePhoto', { ...image, thumb: 'text' }), /图片/);
  const a = await call('a', 'stagePhoto', image);
  const b = await call('b', 'stagePhoto', image);
  await assert.rejects(call('a', 'publishWithMedia', { ...draft, photos: [a.id, b.id] }), /失效/);
  assert.equal(tables.postPhotos.get(a.id).attached, false);
  await assert.rejects(call('a', 'publishWithMedia', { ...draft, key: 'other-key', photos: [a.id] }), /失效/);
  advance(86400000);
  await assert.rejects(call('a', 'publishWithMedia', { ...draft, photos: [a.id] }), /失效/);
  assert.equal(tables.posts.size, 0);
});

test('发布页分次选图、换封面、移除补图，双餐别帖子从详情可以打开大图', async () => {
  const { call, approve } = setup();
  await approve('poster');
  const config = require('../miniprogram/config');
  const oldEnv = config.env;
  const modules = ['../miniprogram/ui', '../miniprogram/pages/compose/index', '../miniprogram/pages/detail/index'];
  modules.forEach(m => delete require.cache[require.resolve(m)]);
  config.env = 'local-test';
  let picked = [], lastCount, preview, route, definition;
  const stagedFiles = new Map();
  const canvas = {
    createImage() {
      return { width: 1500, height: 800, set src(path) { canvas.source = Number(path.split('/').pop()); this.onload(); } };
    },
    getContext: () => ({ fillRect() {}, drawImage() {} })
  };
  global.wx = {
    cloud: { async callFunction({ data }) {
      return { result: { ok: true, data: await call('poster', data.action, data.data) } };
    } },
    chooseMedia: async o => { lastCount = o.count; return { tempFiles: picked.map(i => ({ tempFilePath: '/album/' + i })) }; },
    previewImage: o => { preview = o; },
    redirectTo: o => { route = o.url; },
    createSelectorQuery: () => ({ in() { return this; }, select() { return this; }, fields() { return this; },
      exec(cb) { cb([{ node: canvas }]); } }),
    canvasToTempFilePath(o) {
      assert.equal(o.fileType, 'jpg');
      const path = '/jpeg/' + canvas.source + '-' + o.width;
      stagedFiles.set(path, jpegSample(canvas.source + (o.width <= 156 ? 20 : 0)));
      o.success({ tempFilePath: path });
    },
    getFileSystemManager: () => ({ readFile(o) { o.success({ data: stagedFiles.get(o.filePath) }); },
      unlink(o) { stagedFiles.delete(o.filePath); } })
  };
  global.Page = p => { definition = p; };
  const load = name => {
    require(name);
    return { ...definition, data: structuredClone(definition.data), setData(patch) { Object.assign(this.data, patch); } };
  };
  const event = dataset => ({ currentTarget: { dataset } });
  try {
    const compose = load(modules[1]);
    await compose.onShow();
    picked = [0, 1, 2]; await compose.addPhotos(); assert.equal(lastCount, 9);
    picked = [3, 4, 5, 6, 7, 8, 9]; await compose.addPhotos(); assert.equal(lastCount, 6);
    assert.equal(compose.data.photos.length, 9);
    compose.removePhoto(event({ key: compose.data.photos[2].key }));
    picked = [9]; await compose.addPhotos(); assert.equal(lastCount, 1);
    compose.setCover(event({ key: compose.data.photos[8].key }));
    compose.previewDraft(event({ path: '/album/9' }));
    assert.equal(preview.current, '/album/9'); assert.equal(preview.urls[0], '/album/9');
    compose.choose(event({ i: 1 })); compose.chooseMeal(event({ value: 'dinner' }));
    compose.setData({ title: '午晚餐都供', body: '北门取', day: '2099-05-01', endDay: '2099-05-01', time: '10:30' });
    await compose.submit();
    assert.equal(compose.data.error, ''); assert.match(route, /pages\/detail/);
    assert.equal(stagedFiles.size, 0);
    const detail = load(modules[2]);
    detail.onLoad({ id: route.split('id=')[1] }); await detail.refresh();
    assert.equal(detail.data.post.categoryName, '邻里餐食 · 午餐、晚餐');
    assert.equal(detail.data.post.thumbnails.length, 9);
    assert.equal(detail.data.post.cover, jpegSample(29));
    await detail.loadPhoto(0); assert.equal(detail.data.fullSrc, 'data:image/jpeg;base64,' + jpegSample(9));
  } finally {
    config.env = oldEnv;
    modules.forEach(m => delete require.cache[require.resolve(m)]);
    delete global.wx; delete global.Page;
  }
});

test('超级管理员可以任免动态管理员，权限变更在下一次请求生效', async () => {
  const { call, approve } = setup();
  await approve('r');
  await assert.rejects(call('r', 'stats', { admin: true }), /仅管理员/);
  await assert.rejects(call('admin', 'setAdmin', { id: 'r', role: 'admin' }), /超级管理员/);
  await call('super', 'setAdmin', { id: 'r', role: 'admin' });
  assert.equal((await call('r', 'session')).role, 'admin');
  assert.equal((await call('r', 'stats')).approvedMembers, 1);
  await assert.rejects(call('r', 'setAdmin', { id: 'r', role: 'super' }), /超级管理员/);
  await assert.rejects(call('admin', 'review', { id: 'r', status: 'blocked' }), /管理员/);
  await assert.rejects(call('super', 'setAdmin', { id: 'super', role: 'resident' }), /仅可调整/);
  await call('super', 'setAdmin', { id: 'r', role: 'resident' });
  await assert.rejects(call('r', 'stats'), /仅管理员/);
  assert.equal((await call('r', 'session')).status, 'approved');
});

test('置顶兼容旧帖、栏目和分页，取消后还原，关闭或到期退出大厅', async () => {
  const { call, approve, draft, now, advance } = setup();
  await approve('r');
  const { id } = await call('r', 'publish', { ...draft, category: 'sams', expiresAt: now + 1000 });
  for (let i=0; i<22; i++) { advance(1); await call('r', 'publish', { ...draft, key: 'listing-' + i }); }
  await assert.rejects(call('r', 'setPin', { id, enabled: true }), /仅管理员/);
  await call('admin', 'setPin', { id, enabled: true });
  await call('admin', 'setPin', { id, enabled: true });
  const page = await call('r', 'feed');
  assert.equal(page.items[0].id, id); assert.equal(page.items[0].pinned, true);
  const more = await call('r', 'feed', { cursor: page.next });
  assert.equal(new Set([...page.items,...more.items].map(p => p.id)).size,23);
  assert.ok((await call('r','feed',{ category:'idle' })).items.every(p => p.id !== id));
  await call('admin', 'setPin', { id, enabled: false });
  assert.ok((await call('r','feed')).items.every(p => p.id !== id));
  await call('admin', 'setPin', { id, enabled: true });
  advance(2000);
  assert.equal((await call('r','feed',{category:'sams'})).items.length,0);
  assert.equal((await call('r','detail',{id})).post.pinned,false);
  const other = page.items[1].id;
  await call('admin','setPin',{id:other,enabled:true});
  await call('r','close',{id:other});
  assert.equal((await call('r','detail',{id:other})).post.pinned,false);
});

test('邀请仍需审核，统计覆盖历史数据和截止边界，写入埋点随事务提交产生', async () => {
  const events = [];
  const { call, draft, now, advance } = setup({ recordEvent: e => events.push(e) });
  await call('a','apply',{name:'邻居',building:'2 栋',source:'invite'});
  await assert.rejects(call('a','feed'),/审核/);
  assert.equal((await call('admin','stats')).pending,1);
  await call('admin','review',{id:'a',status:'approved'});
  const post = { ...draft, category:'sams', expiresAt:now+1000 };
  const {id} = await call('a','publish',post); await call('a','publish',post);
  const comment = {id,body:'留一份',room:'302',anonymous:true,key:'example-comment'};
  await call('a','commentWithPublicAlias',comment); await call('a','commentWithPublicAlias',comment);
  assert.deepEqual(events,['invite_application','post_published','comment_created']);
  assert.deepEqual(await call('admin','stats'), {pending:0,approvedMembers:1,activePosts:1,visiblePosts:1,inviteMembers:1});
  advance(1000);
  assert.equal((await call('admin','stats')).activePosts,0);
  await call('admin','hide',{id});
  assert.equal((await call('admin','stats')).visiblePosts,0);
});

test('邻里小帮手从大厅和餐食详情进入，演示对话给出 36 元草稿且确认写明演示订单', async t => {
  const demoConfig = require('../miniprogram/config');
  const oldDemo = demoConfig.offlineDemo;
  demoConfig.offlineDemo = true;
  t.after(() => { demoConfig.offlineDemo = oldDemo; });
  const fs = require('node:fs');
  const path = require('node:path');
  const root = path.resolve(__dirname, '../miniprogram');
  const app = JSON.parse(fs.readFileSync(path.join(root, 'app.json'), 'utf8'));
  assert.ok(app.pages.includes('pages/chat/index'));
  assert.match(fs.readFileSync(path.join(root, 'pages/board/index.wxml'), 'utf8'), /邻里小帮手/);
  assert.match(fs.readFileSync(path.join(root, 'pages/detail/index.wxml'), 'utf8'), /问问这份餐食/);
  assert.match(fs.readFileSync(path.join(root, 'pages/chat/index.wxml'), 'utf8'), /确认提交订单/);
  const model = require('../miniprogram/chat-model');
  const session = model.blankSession();
  const first = model.outgoing(session, '今晚有什么饭');
  const replay = model.outgoing(session, '今晚有什么饭');
  assert.equal(first.messageId, replay.messageId);
  assert.equal(first.conversationId, undefined);
  const asked = model.demoReply(session, first.text);
  assert.equal(model.demoReply(session, first.text), asked);
  assert.equal(asked.offers[0].remainingQty, 7);
  assert.equal(asked.offers[0].unitPriceFen, 1800);
  const booked = model.outgoing(session, '番茄牛腩饭，晚餐两份');
  assert.notEqual(booked.messageId, first.messageId);
  const draftReply = model.demoReply(session, booked.text);
  assert.equal(draftReply.draft.qty, 2);
  assert.equal(draftReply.draft.totalFen, 3600);
  assert.equal(draftReply.draft.unitPriceFen, 1800);
  assert.equal(model.present(draftReply).draft.priceLine, '18 元 × 2');
  assert.equal(model.present(draftReply).draft.totalLine, '合计 36 元');
  assert.equal(model.demoReply(session, booked.text).draft.draftId, draftReply.draft.draftId);
  const config = require('../miniprogram/config');
  const java = require('../miniprogram/java-client');
  const env = config.env;
  let page, route, requests = 0;
  global.wx = {
    getDeviceInfo: () => ({ platform: 'devtools' }),
    navigateTo: ({ url }) => { route = url; },
    showToast() {},
    setNavigationBarTitle() {},
    pageScrollTo() {}
  };
  global.Page = options => {
    page = { ...options, data: structuredClone(options.data), setData(patch) { Object.assign(this.data, patch); } };
  };
  const load = file => {
    delete require.cache[require.resolve(file)];
    require(file);
    return page;
  };
  try {
    config.env = '';
    java.reset();
    java.setTransport(() => { requests += 1; throw new Error('演示模式不应访问 Java'); });
    const board = load('../miniprogram/pages/board/index');
    board.onLoad({ sample: '1' });
    board.openHelper();
    assert.equal(route, '/pages/chat/index?sample=1');
    const detail = load('../miniprogram/pages/detail/index');
    detail.onLoad({ sample: '1', id: 'sample-meal' });
    detail.setData({ post: { category: 'meal', title: '番茄牛腩饭', status: 'open' } });
    detail.askMeal();
    assert.match(route, /^\/pages\/chat\/index\?/);
    assert.match(route, /sample=1/);
    assert.match(decodeURIComponent(route), /番茄牛腩饭/);
    model.consume();
    await detail.bookManual();
    assert.equal(requests, 0);
    assert.match(route, /handoff=1/);
    const chat = load('../miniprogram/pages/chat/index');
    chat.onLoad({ sample: '1', handoff: '1' });
    assert.equal(chat.data.mode, 'demo');
    assert.equal(chat.data.turns[0].draft.source, 'manual');
    assert.equal(chat.data.turns[0].draft.totalFen, 1800);
    assert.match(chat.data.turns[0].text, /演示草稿/);
    await chat.submitOrder({ currentTarget: { dataset: { index: '0', draftId: chat.data.turns[0].draft.draftId } } });
    assert.match(chat.data.turns[0].order.demoNote, /演示订单/);
    assert.equal(requests, 0);
    chat.onLoad({ sample: '1' });
    await chat.send('今晚有什么饭');
    await chat.send('番茄牛腩饭，晚餐两份');
    const card = chat.data.turns.find(turn => turn.draft);
    assert.equal(card.draft.priceLine, '18 元 × 2');
    assert.equal(card.draft.totalLine, '合计 36 元');
    assert.equal(card.draft.stockNote, '草稿未扣库存');
    assert.equal(chat.data.turns.some(turn => turn.order), false);
    const index = chat.data.turns.indexOf(card);
    await chat.submitOrder({ currentTarget: { dataset: { index: String(index), draftId: card.draft.draftId } } });
    assert.match(chat.data.turns[index].order.demoNote, /演示订单/);
    assert.equal(chat.data.turns[index].order.totalFen, 3600);
    await chat.send('今晚有什么饭');
    const again = chat.data.turns.filter(turn => turn.offers && turn.offers.length).pop();
    assert.equal(again.offers[0].remainingQty, 7);
    await chat.send('我的订单');
    const listed = chat.data.turns.filter(turn => turn.orders && turn.orders.length).pop();
    assert.equal(listed.orders.filter(order => order.orderId === chat.data.turns[index].order.orderId).length, 1);
    await chat.send('怎么取餐');
    const rule = chat.data.turns.filter(turn => turn.citations && turn.citations.length).pop();
    const ruleIndex = chat.data.turns.indexOf(rule);
    await chat.openCitation({ currentTarget: { dataset: { index: String(ruleIndex), cite: '0' } } });
    assert.match(chat.data.turns[ruleIndex].citations[0].note, /演示原文/);
    assert.match(chat.data.turns[ruleIndex].citations[0].body, /不要上门/);
    chat.switchMode({ currentTarget: { dataset: { mode: 'real' } } });
    assert.equal(chat.data.mode, 'real');
    assert.equal(chat.data.turns.length, 0);
  } finally {
    config.env = env;
    java.reset();
    delete require.cache[require.resolve('../miniprogram/pages/board/index')];
    delete require.cache[require.resolve('../miniprogram/pages/detail/index')];
    delete require.cache[require.resolve('../miniprogram/pages/chat/index')];
    delete global.Page;
    delete global.wx;
  }
});

test('真实服务失败保持真实模式，确认回包丢失后按原键和草稿只看到同一笔订单', async () => {
  const model = require('../miniprogram/chat-model');
  const java = require('../miniprogram/java-client');
  const config = require('../miniprogram/config');
  const env = config.env;
  let page;
  const calls = [];
  const now = Date.now();
  const offer = model.demoOffer(now);
  const draft = model.demoDraft({ qty: 2, slot: 'dinner', draftId: '00000000-0000-4000-8000-000000000661' }, now);
  const order = {
    draftId: draft.draftId, offerId: draft.offerId, title: draft.title, unitPriceFen: 1800,
    serviceDate: draft.serviceDate, slot: 'dinner', qty: 2, totalFen: 3600, cutoffAt: draft.cutoffAt,
    termsVersion: 1, source: 'agent', pickupNote: draft.pickupNote,
    orderId: '00000000-0000-4000-8000-000000000662', status: 'SUBMITTED',
    createdAt: '2026-12-03T12:00:00+08:00', version: 1
  };
  global.wx = { login: ({ success }) => success({ code: 'test-code' }), getDeviceInfo: () => ({ platform: 'devtools' }), showToast() {}, setNavigationBarTitle() {} };
  global.Page = options => {
    page = { ...options, data: structuredClone(options.data), setData(patch) { Object.assign(this.data, patch); } };
  };
  try {
    config.env = '';
    java.reset();
    java.setTransport(async options => {
      calls.push(options);
      if (options.path === '/api/v1/auth/wechat')
        return { body: { accessToken: 'dev-session', tokenType: 'Bearer', expiresAt: '2099-01-01T00:00:00+08:00' } };
      if (options.path === '/api/v1/me') return { body: { status: 'approved', allowedActions: ['offers.read','chat.send','drafts.create'] } };
      if (options.path === '/api/v1/chat/messages')
        throw Object.assign(new Error('真实服务连不上，请重试'), { code: 'NETWORK' });
      if (options.path.endsWith('/confirm')) return { body: order };
      if (options.path.startsWith('/api/v1/orders')) return { body: { items: [order], nextCursor: null } };
      if (options.path === '/api/v1/order-drafts')
        return { body: { ...draft, source: 'manual', qty: options.data.qty, slot: options.data.slot, totalFen: 1800 * options.data.qty } };
      throw new Error('unexpected ' + options.path);
    });
    await java.loginWechat();
    delete require.cache[require.resolve('../miniprogram/pages/chat/index')];
    require('../miniprogram/pages/chat/index');
    const chat = page;
    chat.onLoad({});
    await chat.onShow();
    assert.equal(chat.data.mode, 'real');
    await chat.send('今晚有什么饭');
    assert.equal(chat.data.mode, 'real');
    assert.match(chat.data.error, /真实服务连不上/);
    assert.equal(chat.data.turns.some(turn => turn.draft || (turn.offers && turn.offers.length)), false);
    const messageId = chat.session.pending.messageId;
    await chat.retry();
    const sent = calls.filter(call => call.path === '/api/v1/chat/messages').map(call => call.data.messageId);
    assert.deepEqual(sent, [messageId, messageId]);
    assert.equal(chat.data.turns.filter(turn => turn.role === 'user').length, 1);
    chat.setData({
      dropResponse: true,
      turns: [model.present({
        conversationId: model.uuid(), messageId: model.uuid(), kind: 'draft', text: '请核对', citations: [], draft
      })]
    });
    const confirmTap = { currentTarget: { dataset: { index: '0', draftId: draft.draftId } } };
    await chat.submitOrder(confirmTap);
    await chat.submitOrder(confirmTap);
    const keys = calls.filter(call => call.path.endsWith('/confirm')).map(call => call.header['Idempotency-Key']);
    assert.equal(keys.length, 2);
    assert.equal(keys[0], keys[1]);
    assert.equal(chat.data.turns[0].order, undefined);
    assert.match(chat.data.error, /未收到确认结果/);
    await chat.lookupOrder(confirmTap);
    assert.equal(chat.data.turns[0].order.orderId, order.orderId);
    assert.equal(chat.data.turns.filter(turn => turn.order).length, 1);
    assert.equal(chat.data.turns[0].order.totalLine, '合计 36 元');
    delete require.cache[require.resolve('../miniprogram/pages/detail/index')];
    require('../miniprogram/pages/detail/index');
    const detail = page;
    detail.onLoad({ id: 'meal-1' });
    const toasts = [];
    global.wx.showToast = ({ title }) => { toasts.push(title); };
    detail.setData({ sample: false, canBook:true, post: { category: 'meal', title: '番茄牛腩饭', status: 'open' }, bookSlot: 'dinner', bookQty: 1 });
    let route = '', handoff;
    global.wx.navigateTo = options => { route = options.url; handoff = options; };
    await detail.bookManual();
    assert.equal(calls.filter(call => call.path === '/api/v1/order-drafts').length, 0);
    assert.match(toasts.join('\n'), /没有供应编号/);
    assert.equal(offer.offerId, '00000000-0000-4000-8000-000000000301');
    detail.setData({ post: { ...detail.data.post, offerId: offer.offerId, offer }, bookMax: Math.min(5, offer.remainingQty) });
    await detail.bookManual();
    // 跳转尚未结束时连点不能重复创建。只有真正的跳转失败才允许沿用原键重试。
    await detail.bookManual();
    assert.equal(calls.filter(call => call.path === '/api/v1/order-drafts').length, 1);
    handoff.fail();
    assert.equal(model.consume(), null);
    await detail.bookManual();
    handoff.success();
    const draftKeys = calls.filter(call => call.path === '/api/v1/order-drafts').map(call => call.header['Idempotency-Key']);
    assert.equal(draftKeys.length, 2);
    assert.equal(draftKeys[0], draftKeys[1]);
    assert.equal(calls.filter(call => call.path.endsWith('/confirm')).length, 2);
    assert.match(route, /handoff=1/);
    assert.doesNotMatch(route, /sample=1/);
    chat.onLoad({ handoff: '1' });
    assert.equal(chat.data.mode, 'real');
    assert.equal(chat.data.turns[0].draft.source, 'manual');
    assert.equal(chat.data.turns[0].draft.qty, 1);
    assert.match(chat.data.turns[0].text, /没有扣库存/);
    assert.equal(chat.data.turns[0].order, undefined);
  } finally {
    config.env = env;
    java.reset();
    delete require.cache[require.resolve('../miniprogram/pages/chat/index')];
    delete require.cache[require.resolve('../miniprogram/pages/detail/index')];
    delete global.Page;
    delete global.wx;
  }
});
