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
