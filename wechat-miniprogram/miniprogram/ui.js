const { env } = require('./config');
const categories = [
  { id: 'idle', name: '闲置转让', unit: '件' },
  { id: 'meal', name: '邻里餐食', unit: '份' },
  { id: 'sams', name: '邻里拼单', unit: '' }
];
async function api(action, data = {}) {
  if (!env)
    throw new Error('请先在 config.js 填写云环境 ID');
  if (!wx.cloud)
    throw new Error('请更新微信后再试');
  const { result } = await wx.cloud.callFunction({ name: 'board', data: { action, data } });
  if (!result || !result.ok) {
    if (result && result.code === 'MEMBERSHIP')
      wx.reLaunch({ url: '/pages/gate/index' });
    const error = new Error(result?.message || '云服务不可用');
    error.code = result?.code;
    throw error;
  }
  return result.data;
}
function displayTime(ts) {
  const d = new Date(ts + 8 * 3600000);
  const iso = d.toISOString();
  return iso.slice(5, 10) + ' ' + iso.slice(11, 16);
}
function decorate(p) {
  const periods = p.mealSlots || [p.category];
  const meal = [periods.includes('lunch') && '午餐', periods.includes('dinner') && '晚餐'].filter(Boolean).join('、');
  const c = categories.find(c => c.id === (meal ? 'meal' : p.category));
  const closed = p.status === 'expired' ? '已截止' : p.category === 'idle' ? '已出' : p.category === 'sams' ? '已结束' : '已截单';
  return { ...p, categoryName: meal ? c.name + ' · ' + meal : c.name, priceLabel: p.price === '' ? '价格待确认' : '¥' + p.price + (c.unit ? ' / ' + c.unit : ''),
    timeLabel: p.expiresAt ? displayTime(p.expiresAt) + ' 截单' : displayTime(p.createdAt) + ' 发布',
    statusLabel: p.status === 'open' ? '进行中' : closed };
}
function message(e) { return e.message || '网络连接失败，请重试'; }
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
module.exports = { requestReminder, api, categories, decorate, displayTime, message, toast, key, confirm };
