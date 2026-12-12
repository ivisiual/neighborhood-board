const test = require('node:test');
const assert = require('node:assert/strict');
const java = require('../miniprogram/java-client');
const config = require('../miniprogram/config');
const trial = require('../miniprogram/trial-config');
const { normalizeTrialOrigin } = require('../miniprogram/trial-origin');
const samples = require('../miniprogram/samples');

test('体验域名只接受 HTTPS DNS 根地址，并规范大小写和末尾斜杠', () => {
  assert.equal(normalizeTrialOrigin(' https://WX.test-domain.cn/ '), 'https://wx.test-domain.cn');
  const invalid = ['', 'http://api.example.org', 'https://localhost', 'https://api.localhost',
    'https://127.0.0.1', 'https://[::1]', 'https://0x7f.0x01', 'https://wx.example.org:8080',
    'https://user:pass@wx.example.org', 'https://wx.example.org/api', 'https://wx.example.org//',
    'https://wx.example.org?env=dev', 'https://wx.example.org/#test', 'https://wx..org',
    'https://-wx.example.org', 'https://wx.' + 'a'.repeat(64) + '.org', 'https://wx.example.org\\foo'];
  for (const input of invalid) assert.equal(normalizeTrialOrigin(input), '', input);
});

function simulate(t) {
  const prior = { base: config.javaBase, trialBase: trial.javaBase, env: config.env, wx: global.wx };
  const runtime = { platform: 'devtools', version: 'develop', logins: 0, requests: [] };
  config.javaBase = 'http://127.0.0.1:8080';
  config.env = '';
  trial.javaBase = 'https://wx.example.org/';
  java.reset();
  global.wx = {
    getDeviceInfo: () => ({platform: runtime.platform}),
    getAccountInfoSync: () => ({miniProgram: {envVersion: runtime.version}}),
    login({success}) { success({code: 'code-' + ++runtime.logins}); },
    request(req) {
      runtime.requests.push({url: req.url, authorization: req.header.Authorization});
      if (req.url.endsWith('/dev/sessions')) {
        req.success({statusCode: 200, data: {accessToken: 'local-test-resident'}});
        return;
      }
      const exchange = req.url.endsWith('/auth/wechat');
      req.success({statusCode: 200, data: exchange ? {accessToken: 'token-' + runtime.logins} : {status: 'approved'}});
    }
  };
  t.after(() => {
    java.reset();
    config.javaBase = prior.base;
    trial.javaBase = prior.trialBase;
    config.env = prior.env;
    if (prior.wx === undefined) delete global.wx;
    else global.wx = prior.wx;
  });
  return runtime;
}

test('开发工具、体验版和真机按环境选择 Java；体验版关闭本地样例和开发凭据', async t => {
  const env = simulate(t);
  await java.loginDev();
  await java.getMe();
  assert.equal(samples.available(), false);
  assert.equal(env.requests[0].url, 'http://127.0.0.1:8080/api/v1/dev/sessions');
  assert.equal(env.logins, 0);
  assert.equal(env.requests[1].authorization, 'Bearer local-test-resident');
  for (const [platform, version] of [['devtools','trial'], ['ios','trial'], ['android','develop']]) {
    env.platform = platform; env.version = version;
    assert.equal(samples.available(), false);
    assert.equal(java.canPreview(), false);
    await assert.rejects(java.loginDev());
    if (!java.isLoggedIn()) await java.loginWechat();
    await java.getMe();
    assert.equal(env.requests.at(-1).url, 'https://wx.example.org/api/v1/me');
    assert.equal(env.requests.at(-1).authorization, 'Bearer token-1');
  }
  assert.equal(env.requests[2].url, 'https://wx.example.org/api/v1/auth/wechat');
  assert.equal(env.logins, 1);
  env.version = 'release';
  await assert.rejects(java.getMe(), /HTTPS/);
  config.javaBase = 'https://wx-release.example.org';
  await java.loginWechat();
  await java.getMe();
  assert.equal(env.requests.at(-1).url, 'https://wx-release.example.org/api/v1/me');
  assert.equal(env.requests.at(-1).authorization, 'Bearer token-2');
  assert.equal(env.requests.filter(r => r.url.endsWith('/dev/sessions')).length, 1);
});

test('体验地址未填或错误会在微信登录前提示准确文件', async t => {
  const env = simulate(t);
  env.version = 'trial';
  for (const bad of ['', 'http://wx.example.org', 'https://127.0.0.1', 'https://wx.example.org/api']) {
    trial.javaBase = bad;
    await assert.rejects(java.getMe(), /trial-config\.js.*HTTPS/);
  }
  assert.equal(env.logins, 0);
  assert.deepEqual(env.requests, []);
});

test('换码进行中切换域名，旧凭据不能用于新的服务', async t => {
  const env = simulate(t);
  env.version = 'trial';
  let finishOld;
  const send = wx.request;
  wx.request = req => {
    if (req.url === 'https://wx.example.org/api/v1/auth/wechat') {
      finishOld = () => req.success({statusCode: 200, data: {accessToken: 'stale'}});
    } else send(req);
  };
  const pending = java.loginWechat();
  await new Promise(done => setImmediate(done));
  trial.javaBase = 'https://another.example.org';
  await java.loginWechat();
  await java.getMe();
  finishOld();
  await assert.rejects(pending, /登录环境已切换/);
  assert.equal(env.requests.at(-1).authorization, 'Bearer token-2');
  assert.ok(env.requests.every(r => r.url.startsWith('https://another.example.org/')));
});
