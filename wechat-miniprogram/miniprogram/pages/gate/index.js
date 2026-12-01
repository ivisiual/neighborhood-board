const { available } = require('../../samples');
Page({
  data: { status: 'loading', name: '', building: '', busy: false, error: '' },
  onLoad(params) { this.source = params.source === 'invite' ? 'invite' : 'direct'; },
  onShow() { return this.refresh(); },
  preview() {
    if (available()) wx.navigateTo({ url: '/pages/board/index?sample=1' });
  },
  refresh() {
    if (available()) {
      this.setData({ status: 'sample', busy: false, error: '' });
      return;
    }
    if (this.data.busy) return;
    const { api, message } = require('../../ui');
    this.setData({ busy: true, error: '' });
    return api('session').then(profile => {
      if (profile.status === 'approved')
        wx.reLaunch({ url: '/pages/board/index' });
      else
        this.setData(profile);
    }).catch(e => {
      this.setData({ error: message(e) });
    }).finally(() => this.setData({ busy: false }));
  },
  update(e) { this.setData({ [e.currentTarget.dataset.field]: e.detail.value }); },
  apply() {
    if (this.data.busy || this.data.status === 'sample') return;
    const { api, message } = require('../../ui');
    this.setData({ busy: true, error: '' });
    return api('apply', { name: this.data.name, building: this.data.building, source: this.source || 'direct' }).then(() => {
      this.setData({ status: 'pending' });
    }).catch(e => {
      this.setData({ error: message(e) });
    }).finally(() => this.setData({ busy: false }));
  }
});
