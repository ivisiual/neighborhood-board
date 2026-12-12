const { available } = require('../../samples');
const java = require('../../java-client');
Page({
  data: { status: 'loading', name: '', building: '', busy: false, error: '', canPreview: false },
  onLoad(params) { this.source = params.source === 'invite' ? 'invite' : 'direct'; this.setData({ canPreview: java.canPreview(), localTestResident: java.usingLocalTestResident() }); },
  onShow() { return this.refresh(); },
  openResident() {
    wx.navigateTo({ url: '/pages/resident/index?source=' + (this.source || 'direct') });
  },
  previewResident() {
    if (java.requestPreview()) wx.navigateTo({ url: '/pages/resident/index?preview=1' });
  },
  preview() {
    if (available()) wx.navigateTo({ url: '/pages/board/index?sample=1' });
  },
  refresh() {
    if (available()) {
      this.setData({ status: 'sample', busy: false, error: '' });
      return;
    }
    if (!require('../../config').env) {
      this.setData({status:'loading', error:''});
      wx.redirectTo({ url: (java.isLoggedIn() ? '/pages/board/index?source=' : '/pages/login/index?source=') + (this.source || 'direct'),
        fail:() => this.setData({error:'大厅暂时无法打开，请重试。'}) });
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
    if (this.data.busy || !['new','rejected'].includes(this.data.status)) return;
    const name = this.data.name.trim(), building = this.data.building.trim();
    if (!name || !building) return this.setData({error:!name ? '请填写小区群昵称' : '请填写所在楼栋'});
    const { api, message } = require('../../ui');
    this.setData({ busy: true, error: '' });
    return api('apply', { name, building, source: this.source || 'direct' }).then(() => {
      this.setData({ status:'pending', name, building });
    }).catch(e => {
      this.setData({ error: message(e) });
    }).finally(() => this.setData({ busy: false }));
  }
});
