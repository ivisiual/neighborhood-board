const { api, categories, message, key, toast, requestReminder } = require('../../ui');
const { canvasFor, preparePhoto } = require('../../photo-tools');
const samples = require('../../samples');
const config = require('../../config');
const java = require('../../java-client');
const board = require('../../resident-board');
const { choices } = require('../../post-filters');
const prompts = ['写下成色、尺寸和交接方式', '写下菜单、份量和取餐地点', '写下商品规格、分摊方式和提货地点'];
function readForm(data, existing) {
  const {category, title, body, price, stock, day, endDay, time} = data;
  const booking = category === 'meal' && data.javaMode && data.booking;
  const periods = existing ? existing.slots : category === 'meal' ? ['lunch','dinner'].filter(slot => data[slot]) : [];
  const expiresAt = existing ? Date.parse(existing.cutoffAt) : endDay && time ? Date.parse(endDay + 'T' + time + ':00+08:00') : 0;
  const unitPriceFen = board.priceInFen(price);
  // 按表单从上到下的顺序收集错误，提交时定位到第一项。
  const errors = {};
  if (!existing && !title.trim()) errors.title = '请填写标题';
  if (!existing && !body.trim()) errors.body = '请填写详情';
  if (price && unitPriceFen === null) errors.price = '请输入 0 至 999999.99 元，最多两位小数';
  else if (booking && unitPriceFen === null) errors.price = '请填写每份单价，免费餐食可填 0';
  if (booking) {
    if (!stock) errors.stock = '请填写可订总份数';
    else if (Number(stock) > 2147483647) errors.stock = '份数最多为 2147483647';
    else if (!/^[1-9]\d*$/.test(stock)) errors.stock = '请填写大于零的整数份数';
    if (data.pickupBusy) errors.pickup = '取餐点载入后，请核对取餐点';
    else if (!data.pickup.some(point => point.code === data.pickupCode)) {
      errors.pickup = data.pickup.length ? '请选择公共取餐点' : '请刷新取餐点并选择一个可用地点';
    }
  }
  if (!existing && category === 'meal') {
    if (!periods.length) errors.slots = '请选择午餐或晚餐，可多选';
    if (!day) errors.day = '请选择供应日期';
  }
  if (!existing && category !== 'idle') {
    const today = new Date(Date.now() + 8 * 3600000).toISOString().slice(0, 10);
    if (!endDay) errors.endDay = '请选择截单日期';
    else if (endDay < today) errors.endDay = '请选择今天或以后的截单日期';
    else if (category === 'meal' && day && endDay > day) errors.endDay = '截单日期最晚为供应当天';
    if (!time) errors.time = '请选择截单时间';
    else if (endDay && !errors.endDay && !(expiresAt > Date.now())) errors.time = '请选择晚于当前时间的截单时间';
  }
  return {errors, booking, periods, expiresAt, unitPriceFen};
}

Page({
  data: { subtypes:choices('idle', true), subtype:'', subtypeIndex:0, javaMode:false, booking:false,
    offerFor:'', stock:'', pickup:[], pickupLabels:[], pickupCode:'', pickupLabel:'', pickupIndex:0, pickupBusy:false, pickupError:'',
    categories, category: 'idle', lunch: true, dinner: false, photos: [], picking: false, publishUnavailable:false, progress: '', templateId: '', grantedTemplate: '', subscribing: false, prompt: prompts[0], title: '', body: '', price: '', day: '', endDay: '', time: '', fieldErrors: {}, busy: false, error: '', ready: false },
  onLoad(params) {
    this.offline = params.sample === '1';
    this.setData({offerFor:params.offerFor || ''});
    if (params.offerFor && wx.setNavigationBarTitle) wx.setNavigationBarTitle({title:'开启餐食预订'});
  },
  async onShow() {
    const revision = this.revision = (this.revision || 0) + 1;
    if (this.offline && samples.available() && !this.data.offerFor) {
      this.setData({ sample:true, publishUnavailable:false, ready:true, error:'', templateId:'', grantedTemplate:'' });
      return;
    }
    this.setData({sample:false, javaMode:!config.env, ready:false, error:''});
    try {
      const profile = await api('session');
      if (revision !== this.revision) return;
      if (profile.status !== 'approved') return wx.reLaunch({url:'/pages/gate/index'});
      if (this.data.offerFor) {
        if (config.env) throw Error('当前服务没有开放餐食预订。');
        const post = await board.getPost(this.data.offerFor);
        if (revision !== this.revision) return;
        if (!post.mine || post.category !== 'meal' || post.state !== 'open' || post.offer || Date.parse(post.cutoffAt) <= Date.now())
          throw Error('仅可为自己尚未截单、尚未开启预订的餐帖开通预订。');
        this.existingPost = post;
        this.setData({category:'meal',title:post.title,day:post.serviceDate,booking:true,
          existingSlots:post.slots.map(id => id === 'lunch' ? '午餐' : '晚餐').join('、'),
          price:this.priceInitialized ? this.data.price : post.displayPriceFen == null ? '' : String(post.displayPriceFen / 100)});
        this.priceInitialized = true;
      }
      const unavailable = !config.env && !this.data.offerFor && !await board.canPublish();
      if (revision !== this.revision) return;
      this.setData({ready:true, publishUnavailable:unavailable, templateId:profile.templateId || '',
        grantedTemplate:this.data.grantedTemplate === profile.templateId ? profile.templateId : ''});
      if (this.data.booking && this.data.category === 'meal') await this.loadPickup();
    } catch (err) {
      if (revision === this.revision) this.setData({error:message(err)});
    }
  },
  onUnload() { this.unloaded = true; this.revision++; this.pickupRevision++; },
  choose(e) {
    const i = Number(e.currentTarget.dataset.i);
    const category = categories[i].id;
    if (this.data.category === category || this.data.busy || this.data.offerFor) return;
    this.pickupRevision = (this.pickupRevision || 0) + 1;
    this.setData({category,prompt:prompts[i],subtypes:choices(category,true),subtype:'',subtypeIndex:0,booking:false,pickupBusy:false,fieldErrors:{},error:''});
  },
  pickSubtype(e) {
    const i = Number(e.detail.value);
    const subtype = this.data.subtypes[i];
    if (subtype) this.setData({subtypeIndex:i,subtype:subtype.id});
  },
  toggleBooking(e) {
    if (!this.data.javaMode || this.data.busy || this.data.offerFor || this.data.category !== 'meal') return;
    this.changeFields({booking:e.detail.value, error:''});
    if (e.detail.value) return this.loadPickup();
  },
  async loadPickup() {
    const version = this.pickupRevision = (this.pickupRevision || 0) + 1;
    this.setData({pickupBusy:true, pickupError:''});
    try {
      const pickup = [];
      const seen = new Set();
      let cursor = '';
      do {
        const result = await java.listPickup(cursor);
        if (version !== this.pickupRevision) return;
        pickup.push(...result.items);
        cursor = result.nextCursor || '';
        if (cursor && seen.has(cursor)) throw Error('取餐点列表已更新，请重试。');
        seen.add(cursor);
      } while (cursor);
      const index = pickup.findIndex(p => p.code === this.data.pickupCode);
      this.changeFields({
        pickupBusy:false, pickup, pickupLabels:['请选择取餐点', ...pickup.map(point => point.label)],
        pickupIndex:index + 1, pickupCode:pickup[index]?.code || '', pickupLabel:pickup[index]?.label || ''
      });
    } catch (err) {
      if (version === this.pickupRevision) this.changeFields({
        pickupBusy:false, pickup:[], pickupLabels:[], pickupIndex:0, pickupError:message(err)
      });
    } finally {
      if (version === this.pickupRevision) this.setData({pickupBusy:false});
    }
  },
  selectPickup(e) {
    const index = Number(e.detail.value);
    const point = this.data.pickup[index - 1];
    this.changeFields({pickupIndex:point ? index : 0,pickupCode:point?.code || '',pickupLabel:point?.label || '',error:''});
  },
  chooseMeal(e) {
    const slot = e.currentTarget.dataset.value;
    if (!this.data.busy && ['lunch', 'dinner'].includes(slot)) this.changeFields({ [slot]: !this.data[slot] });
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
  async stagePhotos(photos, draftKey, active) {
    if (!photos.length) return [];
    const javaMode = !this.data.sample && !require('../../config').env;
    const canvas = javaMode ? null : await canvasFor(this);
    if (!this.uploaded) this.uploaded = new Map();
    const attachments = [];
    for (const [index, photo] of photos.entries()) {
      if (!active()) return;
      this.setData({ progress: '正在处理图片 ' + (index + 1) + '/' + photos.length });
      if (this.data.sample) {
        attachments.push(await preparePhoto(canvas, photo.path));
        continue;
      }
      const cacheKey = draftKey + ':' + photo.key;
      let entry = this.uploaded.get(cacheKey);
      if (!entry || Date.now() - entry.at > 12 * 3600000) {
        let result;
        if (javaMode) {
          const photoRef = await require('../../resident-board').stagePhoto(photo.path, cacheKey);
          result = { id: photoRef.photoId };
        } else {
          const encoded = await preparePhoto(canvas, photo.path);
          if (!active()) return;
          result = await api('stagePhoto', { ...encoded, key: draftKey, photoKey: photo.key });
        }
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
  changeFields(patch) {
    const marked = Object.keys(this.data.fieldErrors);
    if (marked.length) {
      const {errors} = readForm({...this.data, ...patch}, this.existingPost);
      patch.fieldErrors = {};
      for (const field of marked) {
        if (errors[field]) patch.fieldErrors[field] = errors[field];
      }
    }
    this.setData(patch);
  },
  edit(e) { this.changeFields({ [e.currentTarget.dataset.field]: e.detail.value }); },
  showFieldErrors(fieldErrors) {
    const first = Object.keys(fieldErrors)[0];
    this.setData({fieldErrors, error:''}, () => {
      wx.pageScrollTo({selector:'#compose-' + first, offsetTop:-12, duration:200});
    });
  },
  async submit() {
    if (this.unloaded || this.data.busy || this.data.picking || this.data.subscribing || this.data.publishUnavailable || !this.data.ready)
      return;
    const {category, title, body, price, day, stock, pickupCode} = this.data;
    const existing = this.data.offerFor ? this.existingPost : null;
    const {errors, booking, periods, expiresAt, unitPriceFen} = readForm(this.data, existing);
    if (existing && !(expiresAt > Date.now())) {
      this.setData({error:'这条餐帖已截单，无法开启预订。'});
      return;
    }
    if (existing && (!periods.length || !day)) {
      this.setData({error:'原餐帖缺少供应日期或时段，无法开启预订。'});
      return;
    }
    if (Object.keys(errors).length) return this.showFieldErrors(errors);
    const photos = this.data.photos.slice();
    const fields = { category, title, body, price, day, expiresAt, mealSlots: periods };
    if (category !== 'meal' && this.data.subtype) fields.subtype = this.data.subtype;
    if (booking) {
      fields.offer = {enabled:true,serviceDate:day,slots:periods,cutoffAt:existing ? existing.cutoffAt : new Date(expiresAt).toISOString(),
        unitPriceFen,remainingQty:Number(stock),pickupCode};
    }
    const fingerprint = JSON.stringify([this.data.offerFor,fields, photos.map(p => p.key)]);
    if (this.fingerprint !== fingerprint) {
      this.requestKey = key();
      this.fingerprint = fingerprint;
    }
    // 离开表单或切换身份后，不能继续上传、发帖或跳转到旧帖。
    const session = java.sessionVersion();
    const active = () => !this.unloaded && session === java.sessionVersion();
    this.setData({ busy: true, fieldErrors:{}, error: '' });
    try {
      if (existing) {
        await board.openOffer(this.data.offerFor,fields.offer,this.requestKey);
        if (!active()) return;
        const pages = typeof getCurrentPages === 'function' ? getCurrentPages() : [];
        const previous = pages[pages.length - 2];
        if (previous?.route === 'pages/detail/index' && previous.options?.id === this.data.offerFor) wx.navigateBack();
        else wx.redirectTo({url:'/pages/detail/index?id=' + encodeURIComponent(this.data.offerFor)});
        return;
      }
      const attachments = await this.stagePhotos(photos, this.requestKey, active);
      if (!active()) return;
      this.setData({ progress: '正在发布…' });
      const r = this.data.sample ? samples.publish(fields, this.requestKey, attachments)
        : await api(attachments.length || category === 'meal' ? 'publishWithMedia' : 'publish',
          { ...fields, photos: attachments, templateId: this.data.grantedTemplate, key: this.requestKey });
      if (!active()) return;
      wx.redirectTo({ url: '/pages/detail/index?id=' + r.id + (this.data.sample ? '&sample=1' : '') });
    } catch (e) {
      if (!active()) return;
      if (e.code === 'PICKUP_UNAVAILABLE') {
        this.setData({pickupIndex:0, pickupCode:'', pickupLabel:''});
        await this.loadPickup();
        if (!active()) return;
        this.showFieldErrors({pickup:'这个取餐点已停用，请重新选择公共取餐点'});
      } else {
        this.setData({ error: [404,405,501].includes(e.status) ? '发帖或图片服务暂不可用，已保留填写的内容。' : message(e) });
      }
    } finally {
      if (active()) this.setData({ busy: false, progress: '' });
    }
  }
});
