// 小程序只访问 Java 公开接口。令牌留在内存里，不写入存储，也不放进错误文案。
let cachedToken = '';
let loginInFlight = null;
let binding = '';
let transport = null;

function baseUrl() {
  const { javaBase } = require('./config');
  return String(javaBase || '').trim().replace(/\/$/, '');
}

function reset() {
  cachedToken = '';
  loginInFlight = null;
  binding = '';
  transport = null;
}

function setTransport(fn) { transport = fn; }

function fail(message, extra) {
  const error = new Error(message);
  Object.assign(error, extra);
  return error;
}

function headerValue(header, name) {
  if (!header) return '';
  const target = name.toLowerCase();
  const found = Object.keys(header).find(key => key.toLowerCase() === target);
  return found ? String(header[found]) : '';
}

function describe(res) {
  const body = res.data && typeof res.data === 'object' ? res.data : {};
  const traceId = headerValue(res.header, 'X-Trace-Id') || body.traceId || '';
  const retryAfter = headerValue(res.header, 'Retry-After');
  let message = body.message || ('服务返回 ' + res.statusCode);
  if (res.statusCode === 429) message = retryAfter ? '请求过于频繁，请 ' + retryAfter + ' 秒后再试' : '请求过于频繁，请稍后再试';
  if (traceId) message += '（追踪号 ' + traceId + '）';
  return fail(message, { code: body.code || String(res.statusCode), status: res.statusCode, traceId, retryAfter });
}

function http(options) {
  if (transport) return transport(options);
  const base = baseUrl();
  if (!base) return Promise.reject(fail('未配置 Java 地址，真实服务不可用', { code: 'CONFIG' }));
  return new Promise((resolve, reject) => {
    if (!wx.request) {
      reject(fail('当前环境不能连接真实服务', { code: 'UNSUPPORTED' }));
      return;
    }
    wx.request({
      url: base + options.path,
      method: options.method,
      data: options.data,
      header: options.header,
      timeout: 20000,
      success(res) {
        if (res.statusCode >= 200 && res.statusCode < 300) {
          resolve({
            body: res.data,
            status: res.statusCode,
            traceId: headerValue(res.header, 'X-Trace-Id')
          });
          return;
        }
        reject(describe(res));
      },
      fail(error) {
        const detail = error && error.errMsg ? '（' + error.errMsg + '）' : '';
        reject(fail('真实服务连不上，请重试' + detail, { code: 'NETWORK' }));
      }
    });
  });
}

function auth(token, key) {
  const header = { Authorization: 'Bearer ' + token, 'Content-Type': 'application/json' };
  if (key) header['Idempotency-Key'] = key;
  return header;
}

function loginCode() {
  return new Promise((resolve, reject) => {
    const failed = () => reject(fail('微信登录失败，请重新进入或重试。', { code: 'WECHAT_LOGIN' }));
    if (typeof wx.login !== 'function') { failed(); return; }
    wx.login({ timeout: 10000, success: result => result.code ? resolve(result.code) : failed(), fail: failed });
  });
}

async function ensureSession() {
  const base = baseUrl();
  const { communityCode } = require('./config');
  if (!base || !communityCode) throw fail('请配置 Java 服务地址和小区编码。', { code: 'CONFIG' });
  const isLocal = /^http:\/\/(127\.0\.0\.1|localhost)(:\d+)?$/.test(base);
  if (!/^https:\/\//.test(base) && !(isLocal && typeof wx.getDeviceInfo === 'function' && wx.getDeviceInfo().platform === 'devtools'))
    throw fail('真机微信登录需要配置 HTTPS 服务地址。', { code: 'CONFIG' });
  const scope = base + '|' + communityCode;
  if (scope !== binding) {
    binding = scope;
    cachedToken = '';
    loginInFlight = null;
  }
  if (cachedToken) return cachedToken;
  if (loginInFlight) return loginInFlight;
  const exchange = (async () => {
    const code = await loginCode();
    if (loginInFlight !== exchange) throw fail('登录环境已切换，请重试。', { code: 'SESSION' });
    const result = await http({ method: 'POST', path: '/api/v1/auth/wechat',
      data: { code, communityCode }, header: { 'Content-Type': 'application/json' } });
    if (loginInFlight !== exchange) throw fail('登录环境已切换，请重试。', { code: 'SESSION' });
    if (!result.body || typeof result.body.accessToken !== 'string' || !result.body.accessToken)
      throw fail('微信登录没有返回住户凭据。', { code: 'SESSION' });
    cachedToken = result.body.accessToken;
    return cachedToken;
  })();
  loginInFlight = exchange;
  try { return await exchange; } finally { if (loginInFlight === exchange) loginInFlight = null; }
}

async function request(method, path, data, key, refreshSession = false) {
  const token = await ensureSession();
  try {
    const result = await http({ method, path, data, header: auth(token, key) });
    return result.body;
  } catch (error) {
    if (error.status === 401) {
      if (cachedToken === token) cachedToken = '';
      if (refreshSession) return request(method, path, data, key);
    }
    throw error;
  }
}

function getMe() { return request('GET', '/api/v1/me', undefined, undefined, true); }
function applyMembership(body) { return request('POST', '/api/v1/membership/applications', body); }
function collectionPath(path, cursor, serviceDate) {
  const params = [];
  if (serviceDate) params.push('serviceDate=' + encodeURIComponent(serviceDate));
  if (cursor) params.push('cursor=' + encodeURIComponent(cursor));
  return path + (params.length ? '?' + params.join('&') : '');
}
function listOffers(cursor, serviceDate) {
  return request('GET', collectionPath('/api/v1/offers', cursor, serviceDate));
}
function listPickup(cursor) {
  return request('GET', collectionPath('/api/v1/form-options/pickup', cursor));
}
function canPreview() {
  try {
    return /^http:\/\/(127\.0\.0\.1|localhost)(:\d+)?$/.test(baseUrl())
      && wx.getDeviceInfo().platform === 'devtools'
      && wx.getAccountInfoSync().miniProgram.envVersion === 'develop';
  } catch (_) { return false; }
}
// A preview token belongs only to this page's read client, never to the WeChat login session.
async function openPreview() {
  const origin = baseUrl();
  function check() {
    if (!canPreview() || baseUrl() !== origin) throw fail('此预览仅限连接本机 Java 的开发者工具。', { code: 'PREVIEW' });
  }
  check();
  const { body } = await http({ method: 'POST', path: '/api/v1/dev/sessions',
    data: { persona: 'approved' }, header: { 'Content-Type': 'application/json' } });
  if (!body || typeof body.accessToken !== 'string' || !body.accessToken)
    throw fail('未取得测试住户凭据。', { code: 'SESSION' });
  const token = body.accessToken;
  async function read(path) {
    check();
    return (await http({ method: 'GET', path, header: auth(token) })).body;
  }
  return {
    getMe: () => read('/api/v1/me'),
    listOffers: (cursor, day) => read(collectionPath('/api/v1/offers', cursor, day)),
    listPickup: cursor => read(collectionPath('/api/v1/form-options/pickup', cursor))
  };
}
function sendMessage(body) { return request('POST', '/api/v1/chat/messages', body); }
function confirmDraft(draftId, key) {
  return request('POST', '/api/v1/order-drafts/' + encodeURIComponent(draftId) + '/confirm', undefined, key);
}
function listOrders(draftId) {
  return request('GET', draftId ? '/api/v1/orders?draftId=' + encodeURIComponent(draftId) : '/api/v1/orders');
}
function createDraft(body, key) { return request('POST', '/api/v1/order-drafts', body, key); }
function knowledge(docId, revision) {
  return request('GET', '/api/v1/knowledge/' + encodeURIComponent(docId) + '/versions/' + encodeURIComponent(revision));
}

module.exports = {
  reset, setTransport, ensureSession, getMe, applyMembership, listOffers, listPickup, canPreview, openPreview, sendMessage, confirmDraft, listOrders, createDraft, knowledge
};
