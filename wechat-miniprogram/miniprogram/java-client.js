// 小程序只访问 Java 公开接口。令牌留在内存里，不写入存储，也不放进错误文案。
let cachedToken = '';
let transport = null;

function baseUrl() {
  const { javaBase } = require('./config');
  return String(javaBase || '').trim().replace(/\/$/, '');
}

function reset() {
  cachedToken = '';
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
        if (res.statusCode === 401) cachedToken = '';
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

async function ensureSession() {
  if (cachedToken) return cachedToken;
  const { body } = await http({
    method: 'POST',
    path: '/api/v1/dev/sessions',
    data: { persona: 'approved' },
    header: { 'Content-Type': 'application/json' }
  });
  if (!body || typeof body.accessToken !== 'string' || !body.accessToken)
    throw fail('开发会话没有返回令牌', { code: 'SESSION' });
  cachedToken = body.accessToken;
  return cachedToken;
}

async function sendMessage(body) {
  const token = await ensureSession();
  const result = await http({
    method: 'POST',
    path: '/api/v1/chat/messages',
    data: body,
    header: auth(token)
  });
  return result.body;
}

async function confirmDraft(draftId, key) {
  const token = await ensureSession();
  const result = await http({
    method: 'POST',
    path: '/api/v1/order-drafts/' + encodeURIComponent(draftId) + '/confirm',
    header: auth(token, key)
  });
  return result.body;
}

async function listOrders(draftId) {
  const token = await ensureSession();
  const path = draftId ? '/api/v1/orders?draftId=' + encodeURIComponent(draftId) : '/api/v1/orders';
  const result = await http({ method: 'GET', path, header: auth(token) });
  return result.body;
}

async function createDraft(body, key) {
  const token = await ensureSession();
  const result = await http({
    method: 'POST',
    path: '/api/v1/order-drafts',
    data: body,
    header: auth(token, key)
  });
  return result.body;
}

async function knowledge(docId, revision) {
  const token = await ensureSession();
  const result = await http({
    method: 'GET',
    path: '/api/v1/knowledge/' + encodeURIComponent(docId) + '/versions/' + encodeURIComponent(revision),
    header: auth(token)
  });
  return result.body;
}

module.exports = {
  reset, setTransport, ensureSession, sendMessage, confirmDraft, listOrders, createDraft, knowledge
};
