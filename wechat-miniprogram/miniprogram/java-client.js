// 小程序只访问 Java 公开接口。令牌留在内存里，不写入存储，也不放进错误文案。
const config = require('./config');
const trial = require('./trial-config');
const { normalizeTrialOrigin } = require('./trial-origin');
const { readRuntime } = require('./wx-runtime');
let cachedToken = '';
let eventOwner; // undefined until /me verifies the current token; null for an unapproved member.
let loginInFlight = null;
let binding = '';
let transport = null;

function baseUrl() {
  return String(config.javaBase || '').trim().replace(/\/$/, '');
}

function residentService() {
  const runtime = readRuntime();
  const { platform, version } = runtime;
  const trialMode = version === 'trial' || (version === 'develop' && platform !== 'devtools');
  const base = trialMode ? normalizeTrialOrigin(trial.javaBase) : baseUrl();
  const communityCode = config.communityCode;
  if (trialMode && !base)
    throw fail('请在 trial-config.js 填写体验版 HTTPS 请求域名，仅填写域名根地址。', { code: 'CONFIG' });
  if (!base || !communityCode) throw fail('请配置 Java 服务地址和小区编码。', { code: 'CONFIG' });
  const local = /^http:\/\/(127\.0\.0\.1|localhost)(:\d+)?$/.test(base);
  const localTools = platform === 'devtools' && (!version || version === 'develop');
  if (!/^https:\/\//.test(base) && !(local && localTools))
    throw fail('真机微信登录需要配置 HTTPS 服务地址。', { code: 'CONFIG' });
  const channel = trialMode ? 'trial' : version || 'develop';
  const localTestResident = usingLocalTestResident(runtime);
  const scope = [channel, base, communityCode, localTestResident ? 'dev-resident' : 'wechat'].join('|');
  return { base, communityCode, localTestResident, scope };
}

function reset() {
  eventOwner = undefined;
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

function checkService(scope) {
  if (binding !== scope || residentService().scope !== scope)
    throw fail('登录环境已切换，请重试。', { code: 'SESSION' });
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

function http(options, base) {
  if (transport) return transport(options);
  return new Promise((resolve, reject) => {
    if (!wx.request) {
      reject(fail('当前环境不能连接真实服务', { code: 'UNSUPPORTED' }));
      return;
    }
    const config = {
      url: base + options.path,
      header: options.header,
      timeout: 20000,
      success(res) {
        if (options.filePath && typeof res.data === 'string') {
          try { res.data = JSON.parse(res.data); } catch (_) { res.data = {}; }
        }
        if (res.statusCode >= 200 && res.statusCode < 300) {
          let body = options.method === 'OPTIONS' ? headerValue(res.header, 'Allow') : res.data;
          if (options.responseType === 'arraybuffer') {
            const type = String(headerValue(res.header, 'Content-Type')).split(';')[0].toLowerCase();
            if (!['image/jpeg','image/png','image/webp'].includes(type)) {
              reject(fail('图片格式不可用', {code:'MEDIA'})); return;
            }
            body = 'data:' + type + ';base64,' + wx.arrayBufferToBase64(body);
          }
          resolve({
            body,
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
    };
    if (options.filePath) {
      const header = {...options.header};
      delete header['Content-Type'];
      wx.uploadFile({...config, header, name:'file', filePath:options.filePath});
    } else {
      wx.request({...config, method:options.method, data:options.data, responseType:options.responseType || 'text'});
    }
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

async function ensureSession(service = residentService()) {
  const { base, communityCode, scope } = service;
  if (scope !== binding) {
    binding = scope;
    cachedToken = '';
    loginInFlight = null;
  }
  if (cachedToken) return cachedToken;
  if (loginInFlight) return loginInFlight;
  const exchange = (async () => {
    let result;
    if (service.localTestResident) {
      result = await createDevSession(base);
    } else {
      const code = await loginCode();
      if (loginInFlight !== exchange) throw fail('登录环境已切换，请重试。', { code: 'SESSION' });
      checkService(scope);
      result = await http({ method: 'POST', path: '/api/v1/auth/wechat',
        data: { code, communityCode }, header: { 'Content-Type': 'application/json' } }, base);
    }
    if (loginInFlight !== exchange) throw fail('登录环境已切换，请重试。', { code: 'SESSION' });
    checkService(scope);
    if (!result.body || typeof result.body.accessToken !== 'string' || !result.body.accessToken)
      throw fail(service.localTestResident ? '本机服务没有返回测试住户凭据。' : '微信登录没有返回住户凭据。', { code: 'SESSION' });
    eventOwner = undefined;
    cachedToken = result.body.accessToken;
    return cachedToken;
  })();
  loginInFlight = exchange;
  try { return await exchange; } finally { if (loginInFlight === exchange) loginInFlight = null; }
}

async function request(method, path, data, key, refreshSession = false, media = {}) {
  const service = residentService();
  const token = await ensureSession(service);
  checkService(service.scope);
  try {
    const result = await http({ method, path, data, header: auth(token, key), ...media }, service.base);
    checkService(service.scope);
    if (method === 'GET' && path === '/api/v1/me' && cachedToken === token) {
      const me = result.body;
      eventOwner = me?.status === 'approved' && me.memberId && me.communityId
        ? JSON.stringify([service.scope, me.communityId, me.memberId]) : null;
    }
    return result.body;
  } catch (error) {
    if (error.status === 401) {
      checkService(service.scope);
      if (cachedToken === token) cachedToken = '';
      if (refreshSession) return request(method, path, data, key, false, media);
    }
    throw error;
  }
}

function getMe() { return request('GET', '/api/v1/me', undefined, undefined, true); }
// The sender always uses the exact bearer for which /me verified the queue owner.
// A refreshed session must verify its own identity before replaying offline events.
async function eventSession() {
  const service = residentService();
  const token = await ensureSession(service);
  function checkToken() {
    checkService(service.scope);
    if (cachedToken !== token) throw fail('登录身份已切换。', { code: 'SESSION' });
  }
  checkToken();
  if (eventOwner === undefined) {
    await request('GET', '/api/v1/me');
    checkToken();
  }
  const owner = eventOwner;
  if (!owner) return null;
  return { owner, async send(events) {
    checkToken();
    if (eventOwner !== owner) throw fail('住户状态已变化。', { code: 'SESSION' });
    try {
      const result = await http({ method:'POST', path:'/api/v1/events/batch', data:{ events }, header:auth(token) }, service.base);
      return result.body;
    } catch (error) {
      if (error.status === 401 && cachedToken === token) cachedToken = '';
      throw error;
    }
  } };
}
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
function canPreview(runtime = readRuntime()) {
  return /^http:\/\/(127\.0\.0\.1|localhost)(:\d+)?$/.test(baseUrl())
    && runtime.platform === 'devtools' && runtime.version === 'develop';
}

function usingLocalTestResident(runtime = readRuntime()) {
  return config.localTestResident === true && config.communityCode === 'D001' && canPreview(runtime);
}

function createDevSession(origin) {
  return http({ method: 'POST', path: '/api/v1/dev/sessions',
    data: { persona: 'approved' }, header: { 'Content-Type': 'application/json' } }, origin);
}

// A preview token belongs only to this page's read client, never to the WeChat login session.
async function openPreview() {
  const origin = baseUrl();
  function check() {
    if (!canPreview() || baseUrl() !== origin) throw fail('此预览仅限连接本机 Java 的开发者工具。', { code: 'PREVIEW' });
  }
  check();
  const { body } = await createDevSession(origin);
  if (!body || typeof body.accessToken !== 'string' || !body.accessToken)
    throw fail('未取得测试住户凭据。', { code: 'SESSION' });
  const token = body.accessToken;
  async function read(path) {
    check();
    return (await http({ method: 'GET', path, header: auth(token) }, origin)).body;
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
function listOrders(draftId, cursor) {
  const path = collectionPath('/api/v1/orders', cursor);
  const filter = draftId ? (cursor ? '&' : '?') + 'draftId=' + encodeURIComponent(draftId) : '';
  return request('GET', path + filter);
}
function listSellerOrders(cursor) { return request('GET', collectionPath('/api/v1/seller/orders', cursor)); }
function createDraft(body, key) { return request('POST', '/api/v1/order-drafts', body, key); }
function knowledge(docId, revision) {
  return request('GET', '/api/v1/knowledge/' + encodeURIComponent(docId) + '/versions/' + encodeURIComponent(revision));
}

module.exports = {
  request, reset, setTransport, ensureSession, getMe, eventSession, applyMembership, listOffers, listPickup, canPreview, usingLocalTestResident, openPreview, sendMessage, confirmDraft, listOrders, listSellerOrders, createDraft, knowledge
};
