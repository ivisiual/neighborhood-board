const { api, categories, message, key, toast, requestReminder } = require('../../ui');
const { canvasFor, preparePhoto } = require('../../photo-tools');
const samples = require('../../samples');
const prompts = ['写下成色、尺寸和交接方式', '写下菜单、份量和取餐地点', '写下商品规格、分摊方式和提货地点'];
Page({
  data: { categories, category: 'idle', lunch: true, dinner: false, photos: [], picking: false, progress: '', templateId: '', grantedTemplate: '', subscribing: false, prompt: prompts[0], title: '', body: '', price: '', day: '', endDay: '', time: '', busy: false, error: '', ready: false },
  async onShow() {
    if (samples.available()) {
      this.setData({ sample: true, ready: true, error: '', templateId: '', grantedTemplate: '' });
      return;
    }
    this.setData({ sample: false, ready: false, error: '' });
    try {
      const s = await api('session');
      if (s.status !== 'approved')
        wx.reLaunch({ url: '/pages/gate/index' });
      else
        this.setData({ ready: true, templateId: s.templateId || '',
          grantedTemplate: this.data.grantedTemplate === s.templateId ? s.templateId : '' });
    } catch (e) {
      this.setData({ error: message(e) });
    }
  },
  choose(e) { const i = Number(e.currentTarget.dataset.i); this.setData({ category: categories[i].id, prompt: prompts[i] }); },
  chooseMeal(e) {
    const slot = e.currentTarget.dataset.value;
    if (!this.data.busy && ['lunch', 'dinner'].includes(slot)) this.setData({ [slot]: !this.data[slot] });
  },
  async addPhotos() {
    const remaining = 9 - this.data.photos.length;
    if (!remaining || this.data.picking || this.data.busy) return;
    this.setData({ picking: true, error: '' });
    try {
      const result = await wx.chooseMedia({ count: remaining, mediaType: ['image'], sizeType: ['compressed'], sourceType: ['album', 'camera'] });
      const added = result.tempFiles.slice(0, remaining).map(file => ({ key: key(), path: file.tempFilePath }));
      this.setData({ photos: this.data.photos.concat(added) });
    } catch (e) {
      if (!/cancel/i.test(e.errMsg || '')) this.setData({ error: '暂时无法选图，请检查微信相册权限后重试' });
    } finally { this.setData({ picking: false }); }
  },
  removePhoto(e) {
    if (!this.data.busy) this.setData({ photos: this.data.photos.filter(p => p.key !== e.currentTarget.dataset.key) });
  },
  setCover(e) {
    if (this.data.busy || this.data.picking) return;
    const photos = this.data.photos.slice();
    const index = photos.findIndex(p => p.key === e.currentTarget.dataset.key);
    if (index < 1) return;
    const [cover] = photos.splice(index, 1);
    this.setData({ photos: [cover, ...photos] });
  },
  previewDraft(e) {
    wx.previewImage({ current: e.currentTarget.dataset.path, urls: this.data.photos.map(p => p.path) });
  },
  async stagePhotos(photos, draftKey) {
    if (!photos.length) return [];
    const canvas = await canvasFor(this);
    if (!this.uploaded) this.uploaded = new Map();
    const attachments = [];
    for (const [index, photo] of photos.entries()) {
      this.setData({ progress: '正在处理图片 ' + (index + 1) + '/' + photos.length });
      if (this.data.sample) {
        attachments.push(await preparePhoto(canvas, photo.path));
        continue;
      }
      const cacheKey = draftKey + ':' + photo.key;
      let entry = this.uploaded.get(cacheKey);
      if (!entry || Date.now() - entry.at > 12 * 3600000) {
        const encoded = await preparePhoto(canvas, photo.path);
        const result = await api('stagePhoto', { ...encoded, key: draftKey, photoKey: photo.key });
        entry = { id: result.id, at: Date.now() };
        this.uploaded.set(cacheKey, entry);
      }
      attachments.push(entry.id);
    }
    return attachments;
  },
  async toggleReminder() {
    if (this.data.sample || this.data.subscribing || this.data.busy) return;
    if (this.data.grantedTemplate) {
      this.setData({ grantedTemplate: '' });
      return;
    }
    const templateId = this.data.templateId;
    this.setData({ subscribing: true });
    try {
      const accepted = await requestReminder(templateId);
      this.setData({ grantedTemplate: accepted ? templateId : '' });
      if (!accepted) toast('未开启提醒，仍可发布');
    } catch (e) { toast(message(e)); }
    finally { this.setData({ subscribing: false }); }
  },
  edit(e) { this.setData({ [e.currentTarget.dataset.field]: e.detail.value }); },
  async submit() {
    if (this.data.busy || this.data.picking || this.data.subscribing || !this.data.ready)
      return;
    const { category, title, body, price, day, endDay, time } = this.data;
    const expiresAt = endDay && time ? Date.parse(endDay + 'T' + time + ':00+08:00') : 0;
    if (!title.trim() || !body.trim()) {
      this.setData({ error: '请填写标题和详情' });
      return;
    }
    if (category !== 'idle' && !expiresAt) {
      this.setData({ error: '请选择截单日期和时间' });
      return;
    }
    const periods = category === 'meal' ? ['lunch', 'dinner'].filter(slot => this.data[slot]) : [];
    if (category === 'meal' && (!periods.length || !day)) {
      this.setData({ error: '请选择供应日期及至少一个供应时段' });
      return;
    }
    if (category !== 'idle' && (expiresAt <= Date.now() || (category === 'meal' && endDay > day))) {
      this.setData({ error: '截止时间须晚于现在，餐食最迟在供应日当天截单' });
      return;
    }
    if (price && !/^\d{1,6}(\.\d{1,2})?$/.test(price)) {
      this.setData({ error: '请输入有效价格，最多两位小数' });
      return;
    }
    const photos = this.data.photos.slice();
    const fields = { category, title, body, price, day, expiresAt, mealSlots: periods };
    const fingerprint = JSON.stringify([fields, photos.map(p => p.key)]);
    if (this.fingerprint !== fingerprint) {
      this.requestKey = key();
      this.fingerprint = fingerprint;
    }
    this.setData({ busy: true, error: '' });
    try {
      const attachments = await this.stagePhotos(photos, this.requestKey);
      this.setData({ progress: '正在发布…' });
      const r = this.data.sample ? samples.publish(fields, this.requestKey, attachments)
        : await api(attachments.length || category === 'meal' ? 'publishWithMedia' : 'publish',
          { ...fields, photos: attachments, templateId: this.data.grantedTemplate, key: this.requestKey });
      wx.redirectTo({ url: '/pages/detail/index?id=' + r.id + (this.data.sample ? '&sample=1' : '') });
    } catch (e) {
      this.setData({ error: message(e) });
    } finally {
      this.setData({ busy: false, progress: '' });
    }
  }
});
