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
const chatStream = require('./chat-stream');
const streams = new Set();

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
  clearSession();
  redirecting = false;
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

let generation = 0;
let account = null;
let previewRequested = false;
let redirecting = false;

function sessionError() {
  return fail('登录环境已切换或登录已过期，请重新登录。', {code:'SESSION'});
}
function clearSession(purge = false) {
  generation++;
  for (const stream of streams) stream.abort?.();
  streams.clear();
  binding = '';
  cachedToken = '';
  loginInFlight = null;
  eventOwner = undefined;
  account = null;
  previewRequested = false;
  require('./chat-model').consume();
  if (purge) require('./client-events').clear();
}
function isLoggedIn() {
  if (!cachedToken) return false;
  try { return binding === residentService().scope; } catch (_) { return false; }
}
function identity() { return isLoggedIn() ? {...account} : null; }
function sessionVersion() { return generation; }
function showLogin(reason = '') {
  if (redirecting || typeof wx === 'undefined' || !wx.reLaunch) return;
  redirecting = true;
  wx.reLaunch({url:'/pages/login/index?source=direct' + (reason ? '&reason=' + reason : ''),
    complete:()=>{redirecting=false;}});
}
function checkVersion(version, scope) {
  if (version !== generation) throw sessionError();
  checkService(scope);
}
function validPassword(value) {
  return typeof value === 'string' && /^[!-~]{8,32}$/.test(value);
}
async function login(method, phone, password) {
  const service = residentService();
  const {base,communityCode,scope} = service;
  if (method === 'dev' && !service.localTestResident) throw fail('仅限本机开发者工具。',{code:'CONFIG'});
  if (method === 'phone' && (typeof phone !== 'string' || !/^1[3-9][0-9]{9}$/.test(phone) || !validPassword(password)))
    throw fail('请检查手机号和密码格式。',{code:'INPUT'});
  if (binding !== scope) clearSession();
  if (cachedToken) throw fail('请先退出当前账号。',{code:'ACTIVE'});
  if (loginInFlight) {
    if (method === 'wechat' && loginInFlight.method === method) return loginInFlight.promise;
    throw fail('登录中，请稍候。',{code:'BUSY'});
  }
  binding = scope;
  redirecting = false;
  const version = ++generation;
  const promise = (async () => {
    let result;
    if (method === 'dev') result = await createDevSession(base);
    else {
      const data = method === 'wechat' ? {code:await loginCode(),communityCode} : {phone,password,communityCode};
      checkVersion(version,scope);
      result = await http({method:'POST',path:'/api/v1/auth/'+method,data,header:{'Content-Type':'application/json'}},base);
    }
    checkVersion(version,scope);
    const token = result.body?.accessToken;
    if (typeof token !== 'string' || !token) throw fail('未取得登录凭据，请重试。',{code:'SESSION'});
    cachedToken = token;
    eventOwner = undefined;
    account = {method, maskedPhone:method === 'phone' ? phone.slice(0,3)+'****'+phone.slice(-4) : ''};
  })();
  loginInFlight = {method,promise};
  try { await promise; } finally { if (loginInFlight?.promise === promise) loginInFlight = null; }
}
function cancelLogin(version) {
  if (version === generation && loginInFlight) clearSession();
}
function loginWechat() { return login('wechat'); }
function loginPhone(phone,password) { return login('phone',phone,password); }
function loginDev() { return login('dev'); }
async function ensureSession(service = residentService()) {
  if (binding !== service.scope || !cachedToken) throw sessionError();
  return cachedToken;
}
async function logout() {
  const token = cachedToken;
  const base = isLoggedIn() ? residentService().base : '';
  clearSession(true);
  if (!token || !base) return;
  try {
    await http({ method:'POST', path:'/api/v1/auth/logout', header:auth(token) },base);
  } catch (err) {
    if (err.status !== 401) throw err;
  }
}
async function changePassword(currentPassword,newPassword) {
  if (identity()?.method !== 'phone') throw fail('仅手机号登录可修改密码。',{code:'AUTH_METHOD'});
  if (!validPassword(currentPassword) || !validPassword(newPassword))
    throw fail('密码须为 8–32 位英文、数字或符号，不能含空格。',{code:'INPUT'});
  if (currentPassword === newPassword) throw fail('新密码不能与原密码相同。',{code:'INPUT'});
  const version = generation;
  await request('POST','/api/v1/auth/password',{currentPassword,newPassword});
  if (version !== generation) throw sessionError();
  clearSession(true);
}

async function request(method, path, data, key, media = {}) {
  if (!isLoggedIn()) showLogin();
  const service = residentService();
  const version = generation;
  const token = await ensureSession(service);
  checkVersion(version,service.scope);
  try {
    const result = media.stream
      ? await chatStream.receive({url:service.base+path, header:auth(token), data, stream:media.stream,
          describe, check:()=>checkVersion(version,service.scope)})
      : await http({ method,path,data,header:auth(token,key),...media },service.base);
    checkVersion(version,service.scope);
    if (method === 'GET' && path === '/api/v1/me') {
      const me = result.body;
      eventOwner = me?.status === 'approved' && me.memberId && me.communityId
        ? JSON.stringify([service.scope, me.communityId, me.memberId]) : null;
    }
    return result.body;
  } catch (err) {
    checkVersion(version,service.scope);
    if (err.status === 401) {
      clearSession();
      showLogin('expired');
    }
    throw err;
  }
}
function getMe() { return request('GET','/api/v1/me'); }
async function eventSession() {
  if (!isLoggedIn()) return null;
  const scope = binding;
  const version = generation;
  if (eventOwner === undefined) await getMe();
  checkVersion(version,scope);
  const owner = eventOwner;
  if (!owner) return null;
  return { owner, async send(events) {
    checkVersion(version,scope);
    if (eventOwner !== owner) throw sessionError();
    return request('POST','/api/v1/events/batch',{events});
  } };
}
function requestPreview() { previewRequested = canPreview(); return previewRequested; }
function consumePreview() {
  const allowed = previewRequested && canPreview();
  previewRequested = false;
  return allowed;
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
function mealRankings(date, slot) {
  return request('GET', '/api/v1/meal-rankings?date=' + encodeURIComponent(date)
    + (slot ? '&slot=' + encodeURIComponent(slot) : ''));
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
  const version = generation;
  const origin = baseUrl();
  function check() {
    if (generation !== version || !canPreview() || baseUrl() !== origin) throw fail('此预览仅限连接本机 Java 的开发者工具。', { code: 'PREVIEW' });
  }
  check();
  const { body } = await createDevSession(origin);
  check();
  if (!body || typeof body.accessToken !== 'string' || !body.accessToken)
    throw fail('未取得测试住户凭据。', { code: 'SESSION' });
  const token = body.accessToken;
  async function read(path) {
    check();
    const result = await http({ method: 'GET', path, header: auth(token) }, origin);
    check();
    return result.body;
  }
  return {
    getMe: () => read('/api/v1/me'),
    listOffers: (cursor, day) => read(collectionPath('/api/v1/offers', cursor, day)),
    listPickup: cursor => read(collectionPath('/api/v1/form-options/pickup', cursor))
  };
}
async function sendMessage(body, stream) {
  const path = '/api/v1/chat/messages';
  if (!stream || !chatStream.supported()) return request('POST', path, body);
  const version = generation;
  streams.add(stream);
  try {
    return await request('POST', path+'/stream', body, undefined, {stream});
  } catch (err) {
    // 只有旧服务器明确不提供这条路由，且还没收到流事件时才兼容旧接口。
    if (!err.noStreamRoute || version !== generation || stream.cancelled) throw err;
    return request('POST', path, body);
  } finally {
    streams.delete(stream);
    stream.abort = null;
  }
}
function confirmDraft(draftId, key) {
  return request('POST', '/api/v1/order-drafts/' + encodeURIComponent(draftId) + '/confirm', undefined, key);
}
function listOrders(draftId, cursor) {
  const path = collectionPath('/api/v1/orders', cursor);
  const filter = draftId ? (cursor ? '&' : '?') + 'draftId=' + encodeURIComponent(draftId) : '';
  return request('GET', path + filter);
}
function orderPath(id) { return '/api/v1/orders/' + encodeURIComponent(id); }
function getOrder(id) { return request('GET', orderPath(id)); }
function cancelOrder(id, key) { return request('POST', orderPath(id) + '/cancel', undefined, key); }
function completeOrder(id, key) { return request('POST', orderPath(id) + '/complete', undefined, key); }
function listSellerOrders(cursor) { return request('GET', collectionPath('/api/v1/seller/orders', cursor)); }
function createDraft(body, key) { return request('POST', '/api/v1/order-drafts', body, key); }
function knowledge(docId, revision) {
  return request('GET', '/api/v1/knowledge/' + encodeURIComponent(docId) + '/versions/' + encodeURIComponent(revision));
}

module.exports = {
  loginWechat, loginPhone, loginDev, cancelLogin, identity, isLoggedIn, logout, changePassword, validPassword, sessionVersion, showLogin, requestPreview, consumePreview,
  request, reset, setTransport, ensureSession, getMe, eventSession, applyMembership, listOffers, mealRankings, listPickup, canPreview, usingLocalTestResident, openPreview, sendMessage, confirmDraft, listOrders, listSellerOrders, getOrder, cancelOrder, completeOrder, createDraft, knowledge
};
