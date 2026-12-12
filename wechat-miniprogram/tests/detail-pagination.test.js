const test = require('node:test');
const assert = require('node:assert/strict');
const config = require('../miniprogram/config');
const java = require('../miniprogram/java-client');

const post = { id: 'p1', category: 'idle', title: '旧书架', body: '周末来取', status: 'open' };
const draft = { draft: '周六方便吗？', building: '3 栋', room: '0801', anonymous: true };
const pageData = (ids, next = '') => ({
  post, admin: true, items: ids.map(id => ({ id, body: '留言' + id })), next
});

function detailPage(t, cloudCall) {
  const originalEnv = config.env;
  config.env = cloudCall ? 'test' : '';
  const uiModule = require.resolve('../miniprogram/ui');
  const pageModule = require.resolve('../miniprogram/pages/detail/index');
  delete require.cache[uiModule];
  delete require.cache[pageModule];
  const redirects = [];
  global.wx = {
    getDeviceInfo: () => ({ platform: 'devtools' }),
    getAccountInfoSync: () => ({ miniProgram: { envVersion: 'develop' } }),
    reLaunch: ({ url }) => redirects.push(url),
    cloud: { callFunction: ({ data }) => cloudCall(data) }
  };
  let page;
  global.Page = definition => {
    page = { ...definition, data: structuredClone(definition.data),
      setData(patch) { Object.assign(this.data, patch); } };
  };
  require(pageModule);
  page.onLoad({ id: post.id });
  t.after(() => {
    config.env = originalEnv;
    java.reset();
    delete require.cache[uiModule];
    delete require.cache[pageModule];
    delete global.Page;
    delete global.wx;
  });
  return { page, redirects };
}

function deferred() {
  let resolve;
  const promise = new Promise(done => { resolve = done; });
  return { promise, resolve };
}

test('首屏失败整页重试，翻页断网保留正文、留言、游标和正在填写的表单', async t => {
  const cursors = [];
  const retry = deferred();
  const { page } = detailPage(t, ({ data }) => {
    cursors.push(data.cursor);
    if (cursors.length === 1 || cursors.length === 3) throw new Error('网络中断');
    if (cursors.length === 2) return { result: { ok: true, data: pageData(['a', 'b'], 'older') } };
    return retry.promise;
  });
  await page.onShow();
  assert.equal(page.data.post, null);
  assert.equal(page.data.error, '网络中断');
  await page.refresh();
  page.setData(draft);
  await page.more();
  assert.equal(page.data.error, '');
  assert.equal(page.data.moreError, '网络中断');
  assert.equal(page.data.post.body, post.body);
  assert.deepEqual(page.data.items.map(row => row.id), ['a', 'b']);
  assert.equal(page.data.next, 'older');
  for (const [name, value] of Object.entries(draft)) assert.equal(page.data[name], value);
  const pending = page.more();
  await page.more();
  assert.equal(page.data.busy, true);
  assert.deepEqual(cursors, ['', '', 'older', 'older']);
  retry.resolve({ result: { ok: true, data: pageData(['b', 'c', 'c', 'd']) } });
  await pending;
  await page.more();
  assert.deepEqual(page.data.items.map(row => row.id), ['a', 'b', 'c', 'd']);
  assert.equal(page.data.next, '');
  assert.equal(page.data.moreError, '');
  assert.equal(page.data.busy, false);
  assert.equal(cursors.length, 4);
});

test('首屏与重新加载均按留言编号去重并保留服务端顺序', async t => {
  const { page } = detailPage(t, () => ({ result: { ok: true, data: pageData(['b', 'b', 'a', 'b']) } }));
  await page.onShow();
  assert.deepEqual(page.data.items.map(row => row.id), ['b', 'a']);
  await page.refresh();
  assert.deepEqual(page.data.items.map(row => row.id), ['b', 'a']);
});

for (const code of ['GONE', 'MEMBERSHIP']) {
  test('云分页返回 ' + code + ' 时收起帖子、私密资料和大图', async t => {
    const photo = deferred();
    const { page, redirects } = detailPage(t, ({ action, data }) => {
      if (action === 'viewPhoto') return photo.promise;
      return { result: data.cursor ? { ok: false, code, message: '无权查看' } :
        { ok: true, data: pageData(['a'], 'older') } };
    });
    await page.onShow();
    page.setData({ ...draft, gallery: true, fullSrc: 'private' });
    const image = page.loadPhoto(0);
    await page.more();
    photo.resolve({ result: { ok: true, data: { image: 'late' } } });
    await image;
    assert.equal(page.data.post, null);
    assert.deepEqual(page.data.items, []);
    assert.equal(page.data.next, '');
    assert.equal(page.data.admin, false);
    assert.equal(page.data.gallery, false);
    assert.equal(page.data.fullSrc, '');
    assert.equal(page.data.room, '');
    assert.equal(page.data.error, '无权查看');
    assert.equal(page.data.moreError, '');
    assert.deepEqual(redirects, code === 'MEMBERSHIP' ? ['/pages/gate/index'] : []);
  });
}

test('Java 翻页遇失效会话、撤权或已下架均收起已有资料', async t => {
  const { page } = detailPage(t);
  let error;
  java.setTransport(async req => {
    if (req.path.endsWith('/dev/sessions')) return { body: { accessToken: 'detail-test' } };
    if (req.path.endsWith('/comments')) return { body: { items: [{ commentId: 'a', body: '留言' }], nextCursor: 'older' } };
    if (req.path.endsWith('/comments?cursor=older')) throw error;
    assert.equal(req.path, '/api/v1/posts/p1');
    return { body: { postId: 'p1', category: 'idle', title: post.title, state: 'open' } };
  });
  for (const fields of [{ status: 401 }, { status: 403 }, { status: 404 }, { status: 410 }, { code: 'SESSION' }]) {
    if (!java.isLoggedIn()) await java.loginDev();
    await page.onShow();
    assert.equal(page.data.post.id, 'p1');
    error = Object.assign(new Error('无法读取'), fields);
    await page.more();
    assert.equal(page.data.post, null);
    assert.deepEqual(page.data.items, []);
    assert.equal(page.data.next, '');
    assert.equal(page.data.error, '无法读取');
    assert.equal(page.data.moreError, '');
  }
});

test('切走和卸载后的分页应答不会回填旧资料或把住户跳离当前页面', async t => {
  const first = deferred();
  const second = deferred();
  let calls = 0;
  const { page, redirects } = detailPage(t, ({ data }) => {
    if (!data.cursor) return { result: { ok: true, data: pageData(['new'], 'older') } };
    return ++calls === 1 ? first.promise : second.promise;
  });
  await page.onShow();
  const hidden = page.more();
  page.onHide();
  await page.onShow();
  const active = page.more();
  first.resolve({ result: { ok: false, code: 'MEMBERSHIP', message: '旧会话' } });
  await hidden;
  assert.deepEqual(redirects, []);
  assert.deepEqual(page.data.items.map(row => row.id), ['new']);
  assert.equal(page.data.busy, true);
  page.onUnload();
  second.resolve({ result: { ok: true, data: pageData(['private']) } });
  await active;
  assert.equal(page.data.post, null);
  assert.deepEqual(page.data.items, []);
});

test('翻页确认权限失效后，在途留言回执不会重新读取已收起的帖子', async t => {
  const comment = deferred();
  let reads = 0;
  const { page, redirects } = detailPage(t, ({ action, data }) => {
    if (action === 'commentWithPublicAlias') return comment.promise;
    reads++;
    return { result: data.cursor ? { ok: false, code: 'MEMBERSHIP', message: '资格已撤销' } :
      { ok: true, data: pageData(['a'], 'older') } };
  });
  await page.onShow();
  page.setData(draft);
  const sent = page.send();
  await page.more();
  comment.resolve({ result: { ok: true, data: {} } });
  await sent;
  assert.equal(reads, 2);
  assert.equal(page.data.post, null);
  assert.equal(page.data.saving, false);
  assert.deepEqual(redirects, ['/pages/gate/index']);
});

for (const first of ['留言断网', '帖子下架']) {
  test('Java 并发翻页先收到' + first + '，下架一经确认立即清除私密资料', async t => {
    const {page} = detailPage(t);
    const postDone = deferred();
    const commentsDone = deferred();
    let paging = false;
    java.setTransport(async req => {
      if (req.path.endsWith('/dev/sessions')) return {body:{accessToken:'test'}};
      if (req.path.includes('/comments')) {
        if (paging) {
          await commentsDone.promise;
          throw Object.assign(Error('网络中断'), {code:'NETWORK'});
        }
        return {body:{items:[{commentId:'one',body:'留言'}],nextCursor:'older'}};
      }
      if (paging) {
        await postDone.promise;
        throw Object.assign(Error('帖子已下架'), {status:404});
      }
      return {body:{postId:'p1',category:'idle',title:'旧书架',state:'open'}};
    });
    await java.loginDev();
    await page.onShow();
    page.setData({...draft,gallery:true,fullSrc:'private'});
    paging = true;
    const pending = page.more();
    if (first === '留言断网') {
      commentsDone.resolve();
      await new Promise(resolve => setImmediate(resolve));
    }
    postDone.resolve();
    await new Promise(resolve => setImmediate(resolve));
    assert.equal(page.data.post,null);
    assert.deepEqual(page.data.items,[]);
    assert.equal(page.data.gallery,false);
    assert.equal(page.data.fullSrc,'');
    assert.equal(page.data.room,'');
    assert.equal(page.data.next,'');
    commentsDone.resolve();
    await pending;
    assert.equal(page.data.error,'帖子已下架');
    assert.equal(page.data.moreError,'');
  });
}
