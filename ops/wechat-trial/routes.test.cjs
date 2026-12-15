const { test } = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const template = fs.readFileSync(__dirname + '/nginx.conf.template', 'utf8');
const rules = Array.from(template.matchAll(/"~([^"]+)" 1;/g), match => new RegExp(match[1]));
const allows = target => rules.some(rule => rule.test(target));

test('体验版账号入口和登录后的大厅、订单均能到达 Java', () => {
  for (const action of ['phone','wechat','password','logout']) {
    assert.ok(allows('POST:/api/v1/auth/' + action), action);
    assert.equal(allows('GET:/api/v1/auth/' + action), false);
  }
  for (const route of ['me','posts','orders','seller/orders','form-options/pickup']) {
    assert.ok(allows('GET:/api/v1/' + route), route);
  }
  assert.match(template, /proxy_set_header X-Forwarded-For \$remote_addr;/);
  assert.match(template, /proxy_set_header X-Forwarded-Proto https;/);
});

test('体验版不转发开发身份、后台、任意路径或其他账号操作', () => {
  assert.match(template, /default 0;/);
  for (const route of ['POST:/api/v1/dev/sessions','GET:/api/v1/admin/accounts','POST:/api/v1/auth/phone/extra',
    'POST:/api/v1/auth/other','POST:/api/v1/posts/all/close','GET:/internal/v1/turns']) {
    assert.equal(allows(route), false, route);
  }
});

test('体验版仅按住户订单接口约定转发详情、取消和登记取餐', () => {
  const id = 'db1b9dc3-5df5-4307-a894-8f46c51a0ce9';
  const path = '/api/v1/orders/' + id;
  for (const target of ['GET:' + path, 'POST:' + path + '/cancel', 'POST:' + path + '/complete']) {
    assert.ok(allows(target), target);
  }
  for (const target of ['POST:' + path, 'DELETE:' + path, 'GET:' + path + '/cancel',
    'GET:' + path + '/complete', 'POST:' + path + '/refund', 'POST:' + path + '/cancel/extra',
    'POST:/api/v1/orders/all/cancel', 'GET:/api/v1/orders/' + id.slice(1),
    'POST:/api/v1/admin/orders/' + id + '/complete', 'GET:/api/v1/seller/orders/' + id]) {
    assert.equal(allows(target), false, target);
  }
});

test('流式聊天只允许 POST，绕开缓存、压缩与代理缓冲', () => {
  const base = '/api/v1/chat/messages';
  for (const target of [base, base + '/stream']) assert.ok(allows('POST:' + target));
  for (const target of ['GET:' + base + '/stream', 'POST:' + base + '/stream/',
    'POST:' + base + '/stream/extra', 'POST:/internal/v1/turns/stream']) assert.equal(allows(target), false);
  const block = template.match(/location = \/api\/v1\/chat\/messages\/stream \{([\s\S]*?)\n    \}/)?.[1] || '';
  for (const item of ['proxy_buffering off;', 'proxy_cache off;', 'gzip off;', 'proxy_http_version 1.1;',
    'proxy_set_header Accept-Encoding "";', 'if ($neighborhood_wechat_allowed = 0) { return 404; }']) {
    assert.ok(block.includes(item), item);
  }
});
