const { api, decorate, displayTime, message, toast, key, confirm, requestReminder } = require('../../ui');
const samples = require('../../samples');
Page({
  data: { post: null, admin: false, items: [], next: '', busy: false, saving: false, draft: '', building: '', room: '', anonymous: false, error: '', gallery: false, galleryIndex: 0, fullSrc: '', imageMessage: '', imageFailed: false },
  onLoad(params) {
    this.id = params.id || '';
    this.setData({ sample: params.sample === '1' && samples.available() });
    if (this.data.sample && wx.hideShareMenu) wx.hideShareMenu();
  },
  onShow() { this.load(false); },
  onHide() { this.closeGallery(); this.version++; this.setData({ post: null, admin: false, items: [], next: '' }); },
  async load(append) {
    const v = this.version = (this.version || 0) + 1;
    this.setData({ busy: true, error: '' });
    try {
      const cursor = append ? this.data.next : '';
      const r = this.data.sample
        ? samples.detail(this.id, cursor)
        : await api('detail', { id: this.id, cursor });
      if (v !== this.version)
        return;
      const rows = r.items.map(c => ({ ...c, time: displayTime(c.createdAt) }));
      const post = decorate(r.post);
      post.thumbnails = (post.thumbnails || []).map((thumb, index) => ({ index, thumb }));
      this.setData({ post, admin: r.admin, items: (append ? this.data.items : []).concat(rows), next: r.next });
    } catch (e) {
      if (v === this.version)
        this.setData({ post: null, items: [], next: '', error: message(e) });
    } finally {
      if (v === this.version)
        this.setData({ busy: false });
    }
  },
  refresh() { return this.load(false); },
  onPullDownRefresh() { this.refresh().finally(() => wx.stopPullDownRefresh()); },
  more() { if (!this.data.busy && this.data.next)
    this.load(true); },
  edit(e) { this.setData({ draft: e.detail.value }); },
  editAddress(e) {
    const field = e.currentTarget.dataset.field;
    if (field === 'building' || field === 'room') this.setData({ [field]: e.detail.value });
  },
  toggleAnonymous(e) { this.setData({ anonymous: e.detail.value }); },
  async send() {
    const body = this.data.draft.trim();
    if (this.data.saving || !this.data.post || this.data.post.status !== 'open') return;
    if (!body) return toast('请填写留言内容');
    const { building, room, anonymous } = this.data;
    const payload = { body, building: building.trim(), room: room.trim(), anonymous };
    const draftKey = JSON.stringify(payload);
    if (this.lastDraft !== draftKey || !this.commentKey) {
      this.lastDraft = draftKey;
      this.commentKey = key();
    }
    this.setData({ saving: true });
    try {
      if (this.data.sample) {
        samples.addComment(this.id, payload, this.commentKey);
      } else {
        await api(anonymous ? 'commentWithPublicAlias' : 'commentWithPrivacy', { id: this.id, ...payload, key: this.commentKey });
      }
      this.commentKey = null;
      this.lastDraft = null;
      this.setData({ draft: '', building: '', room: '' });
      await this.refresh();
      if (this.data.sample) toast('示例留言已保存');
    } catch (e) {
      toast(message(e));
      await this.refresh();
    } finally {
      this.setData({ saving: false });
    }
  },
  openPhoto(e) {
    const index = Number(e.currentTarget.dataset.index);
    this.setData({ gallery: true, galleryIndex: index });
    this.loadPhoto(index);
  },
  changePhoto(e) {
    const index = e.detail.current;
    if (index === this.data.galleryIndex) return;
    this.setData({ galleryIndex: index });
    this.loadPhoto(index);
  },
  retryPhoto() { if (this.data.imageFailed) this.loadPhoto(this.data.galleryIndex); },
  closeGallery() {
    this.photoVersion = (this.photoVersion || 0) + 1;
    this.setData({ gallery: false, fullSrc: '', imageMessage: '' });
  },
  async loadPhoto(index) {
    const version = this.photoVersion = (this.photoVersion || 0) + 1;
    this.setData({ fullSrc: '', imageFailed: false, imageMessage: '正在读取大图…' });
    try {
      const r = this.data.sample ? samples.viewPhoto(this.id, index) : await api('viewPhoto', { id: this.id, index });
      if (this.photoVersion === version) this.setData({ fullSrc: 'data:image/jpeg;base64,' + r.image, imageMessage: '' });
    } catch (e) {
      if (this.photoVersion !== version) return;
      if (e.code === 'GONE' || e.code === 'MEMBERSHIP') {
        this.closeGallery();
        this.setData({ post: null, items: [], next: '', error: message(e) });
      } else {
        this.setData({ imageMessage: message(e), imageFailed: true });
      }
    }
  },
  async toggleReminder() {
    const post = this.data.post;
    if (this.data.sample || !post || !post.mine || this.data.saving) return;
    const enabled = !post.reminderOn;
    this.setData({ saving: true });
    try {
      if (enabled && !await requestReminder(post.templateId)) {
        toast('未开启微信提醒');
        return;
      }
      await api('setReminder', { id: this.id, enabled, templateId: post.templateId, key: key() });
      await this.refresh();
    } catch (e) { toast(message(e)); }
    finally { this.setData({ saving: false }); }
  },
  async pin() {
    if (this.data.saving || !(this.data.admin || this.data.sample) || !this.data.post) return;
    const enabled = !this.data.post.pinned;
    this.setData({ saving: true });
    try {
      if (this.data.sample) samples.setPin(this.id, enabled);
      else await api('setPin', { id: this.id, enabled });
      await this.refresh();
    } catch (e) { toast(message(e)); }
    finally { this.setData({ saving: false }); }
  },
  async moderate(e) {
    const { action, cid } = e.currentTarget.dataset;
    const prompts = { close: ['结束这条信息？', '结束后将退出大厅，现有留言保留。'], hide: ['下架这条信息？', '住户将无法查看这个帖子和留言。'], removeComment: ['移除这条留言？', '刷新后其他住户将看不到这条留言。'] };
    if ((this.data.sample && action !== 'close') || this.data.saving || !await confirm(...prompts[action]))
      return;
    this.setData({ saving: true });
    try {
      if (this.data.sample) samples.closePost(this.id);
      else await api(action, { id: this.id, commentId: cid || '' });
      if (action === 'hide') {
        wx.reLaunch({ url: '/pages/board/index' });
        return;
      }
      await this.refresh();
    } catch (e) {
      toast(message(e));
    } finally {
      this.setData({ saving: false });
    }
  },
  onShareAppMessage() { return { title: '邻里集 · 小区住户信息', imageUrl: '/assets/share.png', path: '/pages/detail/index?id=' + encodeURIComponent(this.id) }; }
});
