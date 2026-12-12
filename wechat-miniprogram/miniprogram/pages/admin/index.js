const { api, message, isTemporaryError, confirm, toast } = require('../../ui');
const samples = require('../../samples');
Page({
  data: { status: 'pending', items: [], next: '', busy: false, saving: false, error: '', admitted: false, sample: false },
  onLoad(params) { this.setData({ sample: params.sample === '1' && samples.available() }); },
  onShow() {
    if (!this.data.sample && !require('../../config').env) {
      wx.redirectTo({url:'/pages/board/index'});
      return;
    }
    return this.load(false);
  },
  onHide() { this.version++; this.setData({ items: [], next: '', admitted: false, role: '', metrics: null }); },
  async load(append) {
    const v = this.version = (this.version || 0) + 1;
    if (!append)
      this.setData({ items: [], next: '' });
    this.setData({ busy: true, error: '' });
    try {
      if (this.data.status === 'stats') {
        const metrics = this.data.sample ? samples.stats() : await api('stats');
        if (v === this.version) this.setData({ metrics, admitted: true });
        return;
      }
      const r = this.data.sample ? samples.members(this.data.status)
        : await api('members', { status: this.data.status, cursor: append ? this.data.next : '' });
      if (v === this.version)
        this.setData({ admitted: true, role: r.role, items: (append ? this.data.items : []).concat(r.items), next: r.next });
    } catch (e) {
      if (v !== this.version) return;
      if (!append || !isTemporaryError(e)) this.setData({admitted:false, items:[], metrics:null, role:'', next:''});
      this.setData({error:message(e)});
    } finally {
      if (v === this.version)
        this.setData({ busy: false });
    }
  },
  refresh() { return this.load(false); },
  more() { if (!this.data.busy && this.data.next)
    return this.load(true); },
  tab(e) { this.setData({ status: e.currentTarget.dataset.status, metrics: null }); return this.refresh(); },
  section(e) {
    const tab = e.currentTarget.dataset.tab;
    const pages = getCurrentPages();
    const previous = pages[pages.length - 2];
    if (previous && previous.route === 'pages/board/index' && previous.data.sample === this.data.sample) {
      previous.setData({mine:tab === 'mine'});
      previous.setCategory('');
      wx.navigateBack();
    } else {
      wx.redirectTo({ url: '/pages/board/index?tab=' + tab + (this.data.sample ? '&sample=1' : '') });
    }
  },
  compose() { wx.navigateTo({ url: '/pages/compose/index' + (this.data.sample ? '?sample=1' : '') }); },
  async setAdmin(e) {
    const { id, role, name } = e.currentTarget.dataset;
    if (this.data.saving || this.data.role !== 'super') return;
    this.setData({ saving: true });
    try {
      const title = role === 'admin' ? '设为普通管理员' : '移除管理员权限';
      if (!await confirm(title, '确认对「' + name + '」' + title + '？')) return;
      if (this.data.sample) samples.setAdmin(id, role);
      else await api('setAdmin', { id, role });
      await this.refresh();
    } catch (e) { toast(message(e)); }
    finally { this.setData({ saving: false }); }
  },
  async review(e) {
    const { id, name, status } = e.currentTarget.dataset;
    const verbs = { approved: '通过申请', rejected: '拒绝申请', blocked: '撤销资格' };
    if (this.data.saving || !verbs[status]) return;
    this.setData({ saving:true });
    try {
      if (!await confirm(verbs[status], '确认对「' + name + '」' + verbs[status] + '？')) return;
      if (this.data.sample) samples.review(id, status);
      else await api('review', { id, status });
      await this.load(false);
    } catch (e) {
      toast(message(e));
    } finally {
      this.setData({ saving: false });
    }
  }
});
