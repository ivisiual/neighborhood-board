const { env } = require('./config');
const categories = [
  { id: 'idle', name: '闲置转让', unit: '件' },
  { id: 'meal', name: '邻里餐食', unit: '份' },
  { id: 'sams', name: '邻里拼单', unit: '' }
];
async function api(action, data = {}, { redirectOnMembership = true } = {}) {
  if (!env) {
    const board = require('./resident-board');
    switch (action) {
      case 'session': return require('./java-client').getMe();
      case 'feed': return board.feed(data);
      case 'detail': return board.detail(data);
      case 'commentWithPublicAlias':
      case 'commentWithPrivacy': return board.addComment(data);
      case 'publish':
      case 'publishWithMedia': return board.publish(data);
      case 'close': return board.close(data);
      default: throw new Error('请通过小区管理后台处理此操作。');
    }
  }
  if (!wx.cloud)
    throw new Error('请更新微信后再试');
  const { result } = await wx.cloud.callFunction({ name: 'board', data: { action, data } });
  if (!result || !result.ok) {
    if (redirectOnMembership && result && result.code === 'MEMBERSHIP')
      wx.reLaunch({ url: '/pages/gate/index' });
    const error = new Error(result?.message || '云服务不可用');
    error.code = result?.code;
    throw error;
  }
  return result.data;
}
function displayTime(ts) {
  if (!Number.isFinite(ts)) return '';
  const d = new Date(ts + 8 * 3600000);
  const iso = d.toISOString();
  return iso.slice(5, 10) + ' ' + iso.slice(11, 16);
}
function decorate(p) {
  const periods = p.mealSlots || [p.category];
  const meal = [periods.includes('lunch') && '午餐', periods.includes('dinner') && '晚餐'].filter(Boolean).join('、');
  const c = categories.find(c => c.id === (meal ? 'meal' : p.category));
  const type = p.subtype && require('./post-filters').choices(p.category,true).find(item => item.id === p.subtype);
  const categoryName = [c.name, meal || type?.label].filter(Boolean).join(' · ');
  const closed = p.status === 'expired' ? '已截止' : p.category === 'idle' ? '已出' : p.category === 'sams' ? '已结束' : '已截单';
  return { ...p, categoryName, priceLabel: p.price === '' ? '价格待确认' : '¥' + p.price + (c.unit ? ' / ' + c.unit : ''),
    timeLabel: p.expiresAt ? displayTime(p.expiresAt) + ' 截单' : displayTime(p.createdAt) + ' 发布',
    statusLabel: p.status === 'open' ? '进行中' : closed };
}
function message(e) { return e.message || '网络连接失败，请重试'; }
function isTemporaryError(e) {
  return e.code === 'NETWORK' || e.status === 408 || e.status === 429 ||
    (e.status >= 500 && e.status < 600) || (!e.status && !e.code && /timeout|network|网络|超时/i.test(e.errMsg || e.message || ''));
}
function toast(text) { wx.showToast({ title: text, icon: 'none' }); }
function key() { return Date.now().toString(36) + '-' + Math.random().toString(36).slice(2); }
function confirm(title, content) { return new Promise(resolve => wx.showModal({ title, content, confirmColor: '#285c46', success: r => resolve(r.confirm), fail: () => resolve(false) })); }
function requestReminder(templateId) {
  return new Promise((resolve, reject) => {
    if (!templateId || !wx.requestSubscribeMessage) {
      reject(new Error('微信提醒暂不可用'));
      return;
    }
    wx.requestSubscribeMessage({
      tmplIds: [templateId],
      success: result => resolve(result[templateId] === 'accept'),
      fail: () => reject(new Error('未能开启微信提醒，可稍后再试'))
    });
  });
}
module.exports = { requestReminder, api, categories, decorate, displayTime, message, isTemporaryError, toast, key, confirm };
