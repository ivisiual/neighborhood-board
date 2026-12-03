const { api, categories, decorate, message } = require('../../ui');
const samples = require('../../samples');
Page({
  data: { tabs: [{ id: '', name: '全部' }, ...categories], category: '', mine: false, items: [], next: '', busy: false, admin: false, admitted: false, error: '', sample: false },
  onLoad(params) { this.setData({ mine: params.tab === 'mine', sample: params.sample === '1' && samples.available() }); },
  onShow() { this.reload(); },
  onHide() { this.version++; this.setData({ items: [], admin: false, admitted: false, next: '' }); },
  async reload() {
    const v = this.version = (this.version || 0) + 1;
    this.setData({ items: [], next: '', busy: true, error: '' });
    if (wx.setNavigationBarTitle) wx.setNavigationBarTitle({ title: this.data.mine ? '我的发布' : '邻里集' });
    try {
      if (this.data.sample) {
        if (!samples.available()) throw new Error('请重新进入小区大厅');
        this.setData({ admitted: true });
        await this.fetchPage(v, '');
        return;
      }
      const profile = await api('session');
      if (v !== this.version)
        return;
      if (profile.status !== 'approved') {
        this.setData({ admin: false, admitted: false });
        wx.reLaunch({ url: '/pages/gate/index' });
        return;
      }
      this.setData({ admin: profile.admin, admitted: true });
      await this.fetchPage(v, '');
    } catch (e) {
      if (v === this.version)
        this.setData({ error: message(e) });
    } finally {
      if (v === this.version)
        this.setData({ busy: false });
    }
  },
  async fetchPage(v, cursor) {
    const filters = { mine: this.data.mine, category: this.data.category, cursor };
    const r = this.data.sample ? samples.feed(filters) : await api('feed', filters);
    if (v !== this.version) return;
    const batch = r.items.map(decorate);
    if (!cursor) { this.setData({ items: batch, next: r.next }); return; }
    const patch = { next: r.next };
    const start = this.data.items.length;
    const seen = new Set(this.data.items.map(item => item.id));
    batch.filter(item => !seen.has(item.id)).forEach((item, index) => { patch['items[' + (start + index) + ']'] = item; });
    this.setData(patch);
  },
  async more() {
    if (this.data.busy || !this.data.next)
      return;
    const v = this.version;
    this.setData({ busy: true, error: '' });
    try {
      await this.fetchPage(v, this.data.next);
    } catch (e) {
      if (v === this.version)
        this.setData({ error: message(e) });
    } finally {
      if (v === this.version)
        this.setData({ busy: false });
    }
  },
  filter(e) { this.setData({ category: e.currentTarget.dataset.id }); this.reload(); },
  section(e) {
    const mine = e.currentTarget.dataset.tab === 'mine';
    if (mine === this.data.mine) return;
    this.setData({ mine, category: '' });
    wx.pageScrollTo({ scrollTop: 0, duration: 0 });
    return this.reload();
  },
  open(e) { wx.navigateTo({ url: '/pages/detail/index?id=' + e.currentTarget.dataset.id + (this.data.sample ? '&sample=1' : '') }); },
  openResident() { wx.navigateTo({ url: '/pages/resident/index' }); },
  openHelper() { wx.navigateTo({ url: '/pages/chat/index' + (this.data.sample ? '?sample=1' : '') }); },
  compose() { wx.navigateTo({ url: '/pages/compose/index' }); },
  onShareAppMessage() {
    return { title: '邀请你加入邻里集', path: '/pages/gate/index?source=invite', imageUrl: '/assets/share.png' };
  },
  manage() {
    if (this.data.admin || this.data.sample)
      wx.navigateTo({ url: '/pages/admin/index' + (this.data.sample ? '?sample=1' : '') });
  },
  onPullDownRefresh() { this.reload().finally(() => wx.stopPullDownRefresh()); }
});
