const { api, decorate, displayTime, message, isTemporaryError, toast, key, confirm, requestReminder } = require('../../ui');
const samples = require('../../samples');
const java = require('../../java-client');
const events = require('../../client-events');
const sharing = require('../../post-share');
const { detailUnavailable } = require('../../resident-board');
const { yuan, demoDraft, offerIdFor, stage, uuid } = require('../../chat-model');

function detailApi(action, data) {
  // 仅当前访问可以在清理私密资料后跳到资格页。
  return api(action, data, { redirectOnMembership: false });
}

function accessLost(error) {
  return ['GONE', 'MEMBERSHIP', 'SESSION'].includes(error.code) || [401, 403].includes(error.status);
}

function cutoffReached(post) {
  const now = Date.now();
  return (post.expiresAt && post.expiresAt <= now) || Date.parse(post.offer?.cutoffAt) <= now;
}

function matchesSelection(draft, offer, slot, qty) {
  return draft?.draftId && draft.offerId === offer.offerId && draft.slot === slot && draft.qty === qty &&
    draft.serviceDate === offer.serviceDate && draft.termsVersion === offer.termsVersion &&
    draft.unitPriceFen === offer.unitPriceFen && draft.totalFen === offer.unitPriceFen * qty &&
    Date.parse(draft.expiresAt) > Date.now();
}

function mergeComments(previous, incoming) {
  const items = previous.slice();
  const seen = new Set(previous.map(comment => comment.id));
  for (const comment of incoming) {
    if (seen.has(comment.id)) continue;
    seen.add(comment.id);
    items.push({ ...comment, time: displayTime(comment.createdAt) });
  }
  return items;
}

Page({
  data: { canShare:false, sharePending:false, shareCover:'', canBook:false, canChat:false, serviceError:'', post: null, admin: false, items: [], next: '', busy: false, saving: false, draft: '', building: '', room: '', anonymous: false, error: '', moreError: '', gallery: false, galleryIndex: 0, fullSrc: '', imageMessage: '', imageFailed: false, bookSlot: 'dinner', bookQty: 1, bookTotal:'', commentError:'' },
  onLoad(params) {
    this.id = params.id || '';
    this.session = java.sessionVersion();
    this.javaMode = !require('../../config').env && !(params.sample === '1' && samples.available());
    const standalone = typeof getCurrentPages === 'function' && getCurrentPages().length === 1;
    this.setData({javaMode:this.javaMode, standalone});
    this.setData({ sample: params.sample === '1' && samples.available() });
    if (this.data.sample && wx.hideShareMenu) wx.hideShareMenu();
  },
  onReady() {
    this.canvasReady = true;
    this.prepareShare();
  },
  onShow() {
    this.inactive = false;
    this.sessionChanged();
    if (this.javaMode && /^(sample-|local-)/.test(this.id)) {
      wx.redirectTo({url:'/pages/board/index'}); return;
    }
    if (this.javaMode && !java.isLoggedIn() && sharing.detailPath(this.id)) {
      wx.reLaunch({url:'/pages/login/index?source=invite&postId=' + this.id});
      return;
    }
    this.viewEvent = this.viewEvent || 'pending';
    return this.load(false);
  },
  onHide() { this.viewEvent = null; this.inactive = true; this.clearDetail(); },
  onUnload() { this.onHide(); },
  sessionChanged() {
    if (!this.javaMode || this.session === java.sessionVersion()) return false;
    this.session = java.sessionVersion();
    // 同一账号往返可以保留未发送的内容，换号时必须先清掉住址和草稿重试键。
    this.denyAccess(Error('登录身份已变化，请重新加载。'));
    return true;
  },
  clearDetail(error = '') {
    this.version = (this.version || 0) + 1;
    this.visit = (this.visit || 0) + 1;
    this.closeGallery();
    this.cancelShare();
    this.setData({canShare:false, sharePending:false, shareCover:''});
    this.setData({ canChat:false, canBook:false, serviceError:'', post: null, admin: false, items: [], next: '', busy: false, saving:false, bookMax:0, bookQty:1, bookTotal:'', moreError:'', commentError:'', error });
  },
  denyAccess(error) {
    this.clearDetail(message(error));
    this.commentKey = null;
    this.lastDraft = null;
    this.manualKey = null;
    this.manualPayload = null;
    this.setData({ draft: '', building: '', room: '', anonymous: false, bookSlot:'dinner', bookSlots:[] });
    if (error.code === 'MEMBERSHIP') wx.reLaunch({ url: '/pages/gate/index' });
  },
  async load(append) {
    if (this.sessionChanged() && append) return;
    if (this.inactive || (append && (this.data.busy || !this.data.next))) return;
    const v = this.version = (this.version || 0) + 1;
    const session = java.sessionVersion();
    this.setData({ busy: true, error: '', moreError: '' });
    try {
      const cursor = append ? this.data.next : '';
      const r = this.data.sample
        ? samples.detail(this.id, cursor)
        : await detailApi('detail', { id: this.id, cursor });
      if (v !== this.version)
        return;
      if (this.javaMode && (r.post.id !== this.id || r.post.status === 'hidden'))
        return this.denyAccess(Error('原帖已不可用，请返回小区大厅。'));
      if (this.javaMode && !append && r.post.category === 'meal') {
        try {
          const me = await java.getMe();
          if (v !== this.version) return;
          if (me.status !== 'approved') return this.denyAccess(Error('住户资格已变化，请重新进入小区。'));
          const actions = me.allowedActions || [];
          this.setData({canBook:actions.includes('drafts.create'), canChat:actions.includes('chat.send'), serviceError:''});
        } catch (err) {
          if (v !== this.version) return;
          if (!isTemporaryError(err)) throw err;
          this.setData({canChat:false, canBook:false, serviceError:'暂时无法查询餐食服务，请刷新。'});
        }
      }
      const items = mergeComments(append ? this.data.items : [], r.items);
      const expired = this.javaMode && r.post.category === 'meal' && r.post.status === 'open' && cutoffReached(r.post);
      const post = decorate(expired ? {...r.post, status:'expired'} : r.post);
      if (expired) this.setData({canBook:false});
      post.thumbnails = (post.thumbnails || []).map((thumb,index) => ({index, src:this.javaMode ? thumb : 'data:image/jpeg;base64,' + thumb}));
      if (post.offer && Number.isFinite(post.offer.unitPriceFen)) post.priceLabel = '¥' + (post.offer.unitPriceFen / 100) + ' / 份';
      post.canOpenOffer = this.javaMode && post.mine && post.category === 'meal' && post.status === 'open' && !post.offer && post.expiresAt > Date.now();
      const slots = post.offer?.slots || post.mealSlots || [];
      const bookSlot = slots.includes(this.data.bookSlot) ? this.data.bookSlot : slots[0] || '';
      const bookMax = post.offer ? Math.min(5,post.offer.remainingQty) : 5;
      const bookQty = bookMax > 0 ? Math.max(1, Math.min(bookMax, this.data.bookQty)) : 0;
      this.setData({bookSlots:slots.map(id=>({id,label:id==='lunch'?'午餐':'晚餐'})),bookSlot,bookMax,bookQty,bookTotal:bookMax ? yuan(post.offer?.unitPriceFen * bookQty) : ''});
      const canShare = !this.data.sample && sharing.openPost(post, this.id);
      const reuse = append && canShare && this.shareVisit?.session === session &&
        this.data.post?.thumbnails[0]?.src === post.thumbnails[0]?.src;
      this.setData({ post, admin: r.admin, items, next: r.next });
      if (!reuse) this.startShare(canShare, session);
      if (this.javaMode && this.viewEvent === 'pending') {
        this.viewEvent = 'recorded';
        events.track('post_view', post.id);
      }
    } catch (e) {
      if (v !== this.version) return;
      if (detailUnavailable(e)) this.denyAccess(e);
      else if (append) this.setData({ moreError: message(e) });
      else this.clearDetail(message(e));
    } finally {
      if (v === this.version)
        this.setData({ busy: false });
    }
  },
  refresh() { return this.load(false); },
  onPullDownRefresh() { this.refresh().finally(() => wx.stopPullDownRefresh()); },
  more() { return this.load(true); },
  backToBoard() {
    const stack = typeof getCurrentPages === 'function' ? getCurrentPages() : [];
    if (stack[stack.length - 2]?.route === 'pages/board/index') return wx.navigateBack();
    wx.redirectTo({url:'/pages/board/index' + (this.data.sample ? '?sample=1' : '')});
  },
  async showIdentity(e) {
    if (this.sessionChanged()) return;
    const id = e.currentTarget.dataset.id;
    const version = this.version;
    try {
      const c = await require('../../resident-board').commentIdentity(id);
      if (version !== this.version) return;
      const a = c.privateAuthor;
      if (!a) return wx.showModal({title:'留言信息',content:c.authorLabel || '匿名住户',showCancel:false});
      wx.showModal({title:'留言者信息', content:[a.nickname, a.building, a.room].filter(Boolean).join(' · '), showCancel:false});
    } catch (err) {
      if (version !== this.version) return;
      if (accessLost(err)) this.denyAccess(err);
      else toast(err.status === 404 ? '私密信息暂不可用' : message(err));
    }
  },
  edit(e) { this.setData({draft:e.detail.value, commentError:''}); },
  editAddress(e) {
    const field = e.currentTarget.dataset.field;
    if (field === 'building' || field === 'room') this.setData({ [field]: e.detail.value });
  },
  toggleAnonymous(e) { this.setData({ anonymous: e.detail.value }); },
  async send() {
    if (this.sessionChanged()) return;
    const body = this.data.draft.trim();
    if (this.data.saving || !this.data.post || this.data.post.status !== 'open') return;
    if (!body) return toast('请填写留言内容');
    const visit = this.visit;
    const { building, room, anonymous } = this.data;
    const payload = { body, building: building.trim(), room: room.trim(), anonymous };
    const draftKey = JSON.stringify(payload);
    if (this.lastDraft !== draftKey || !this.commentKey) {
      this.lastDraft = draftKey;
      this.commentKey = key();
    }
    this.setData({ saving:true, commentError:'' });
    try {
      if (this.data.sample) {
        samples.addComment(this.id, payload, this.commentKey);
      } else {
        await detailApi(anonymous ? 'commentWithPublicAlias' : 'commentWithPrivacy', { id: this.id, ...payload, key: this.commentKey });
      }
      if (visit !== this.visit) return;
      this.commentKey = null;
      this.lastDraft = null;
      this.setData({ draft: '', building: '', room: '' });
      await this.refresh();
      if (visit === this.visit) toast(this.data.sample ? '示例留言已保存' : '留言已发表');
    } catch (e) {
      if (visit !== this.visit) return;
      if (detailUnavailable(e)) return this.denyAccess(e);
      this.setData({commentError:message(e)});
      if (!isTemporaryError(e)) await this.refresh();
    } finally {
      if (visit === this.visit) this.setData({ saving: false });
    }
  },
  openPhoto(e) {
    const index = Number(e.currentTarget.dataset.index);
    if (this.sessionChanged() || !this.data.post?.thumbnails[index]) return;
    this.setData({ gallery: true, galleryIndex: index });
    this.loadPhoto(index);
  },
  changePhoto(e) {
    const index = e.detail.current;
    if (!this.data.gallery || !this.data.post?.thumbnails[index] || index === this.data.galleryIndex) return;
    this.setData({ galleryIndex: index });
    this.loadPhoto(index);
  },
  retryPhoto() { if (this.data.imageFailed) this.loadPhoto(this.data.galleryIndex); },
  closeGallery() {
    this.photoVersion = (this.photoVersion || 0) + 1;
    this.setData({ gallery: false, fullSrc: '', imageMessage: '' });
  },
  async loadPhoto(index) {
    if (this.sessionChanged()) return;
    const visit = this.visit;
    const version = this.photoVersion = (this.photoVersion || 0) + 1;
    this.setData({ fullSrc: '', imageFailed: false, imageMessage: '正在读取大图…' });
    try {
      let fullSrc;
      if (this.javaMode) {
        fullSrc = await require('../../resident-board').photo(this.data.post.photoIds[index], 'original');
      } else {
        const r = this.data.sample ? samples.viewPhoto(this.id, index) : await detailApi('viewPhoto', { id:this.id, index });
        fullSrc = 'data:image/jpeg;base64,' + r.image;
      }
      if (this.photoVersion === version) this.setData({fullSrc, imageMessage:''});
    } catch (e) {
      // 换图只能淘汰上一张图片，当前页面上的撤权响应仍然有效。
      if (this.visit !== visit) return;
      if (accessLost(e)) {
        this.denyAccess(e);
      } else if (this.photoVersion === version) {
        this.setData({ imageMessage: message(e), imageFailed: true });
      }
    }
  },
  async toggleReminder() {
    const post = this.data.post;
    if (this.data.sample || !post || !post.mine || this.data.saving) return;
    const visit = this.visit;
    const enabled = !post.reminderOn;
    this.setData({ saving: true });
    try {
      if (enabled) {
        const accepted = await requestReminder(post.templateId);
        if (visit !== this.visit) return;
        if (!accepted) return toast('未开启微信提醒');
      }
      await detailApi('setReminder', { id: this.id, enabled, templateId: post.templateId, key: key() });
      if (visit === this.visit) await this.refresh();
    } catch (e) { this.actionError(e, visit); }
    finally { if (visit === this.visit) this.setData({ saving: false }); }
  },
  async pin() {
    if (this.data.saving || !(this.data.admin || this.data.sample) || !this.data.post) return;
    const visit = this.visit;
    const enabled = !this.data.post.pinned;
    this.setData({ saving: true });
    try {
      if (this.data.sample) samples.setPin(this.id, enabled);
      else await detailApi('setPin', { id: this.id, enabled });
      if (visit === this.visit) await this.refresh();
    } catch (e) { this.actionError(e, visit); }
    finally { if (visit === this.visit) this.setData({ saving: false }); }
  },
  async moderate(e) {
    const { action, cid } = e.currentTarget.dataset;
    const visit = this.visit;
    const prompts = { close: ['结束这条信息？', '结束后将退出大厅，现有留言保留。'], hide: ['下架这条信息？', '住户将无法查看这个帖子和留言。'], removeComment: ['移除这条留言？', '刷新后其他住户将看不到这条留言。'] };
    if ((this.data.sample && action !== 'close') || this.data.saving) return;
    if (!await confirm(...prompts[action]) || visit !== this.visit || this.data.saving) return;
    this.setData({ saving: true });
    try {
      if (this.data.sample) samples.closePost(this.id);
      else await detailApi(action, { id: this.id, commentId: cid || '', version: this.data.post.version });
      if (visit !== this.visit) return;
      if (action === 'hide') {
        this.clearDetail();
        wx.reLaunch({ url: '/pages/board/index' });
        return;
      }
      await this.refresh();
    } catch (e) {
      this.actionError(e, visit, [404,405,501].includes(e.status) ? '此操作暂不可用，请稍后刷新帖子' : message(e));
    } finally {
      if (visit === this.visit) this.setData({ saving: false });
    }
  },
  actionError(error, visit, label = message(error)) {
    if (visit !== this.visit) return;
    if (accessLost(error)) this.denyAccess(error);
    else toast(label);
  },
  mayShare() {
    return !this.inactive && this.shareVisit && !this.data.sample && sharing.openPost(this.data.post, this.id) &&
      (!this.javaMode || (java.isLoggedIn() && this.shareVisit.session === java.sessionVersion()));
  },
  cancelShare() {
    const visit = this.shareVisit;
    this.shareVisit = null;
    if (visit?.timer) clearTimeout(visit.timer);
    visit?.stop?.();
  },
  startShare(canShare, session) {
    this.cancelShare();
    const sharePending = canShare && !!this.data.post.thumbnails[0]?.src;
    this.setData({canShare, sharePending, shareCover:''});
    if (!canShare) return;
    const visit = this.shareVisit = {session};
    if (!sharePending) return;
    // Start the deadline before onReady so even a missing canvas cannot block sharing.
    visit.cancelled = new Promise(resolve => { visit.stop = resolve; });
    visit.timer = setTimeout(() => this.finishShare(visit, ''), 1500);
    this.prepareShare();
  },
  finishShare(visit, path) {
    if (this.shareVisit !== visit || !this.data.sharePending) return;
    clearTimeout(visit.timer);
    visit.stop();
    const canShare = !!this.mayShare();
    this.setData({canShare, sharePending:false, shareCover:canShare ? path : ''});
  },
  async prepareShare() {
    const visit = this.shareVisit;
    if (!this.canvasReady || !this.data.sharePending || !visit || visit.started) return;
    visit.started = true;
    const current = () => this.shareVisit === visit && this.data.sharePending && this.mayShare();
    try {
      const path = await sharing.prepareCover(this, this.data.post.thumbnails[0].src, current, visit.cancelled);
      this.finishShare(visit, path);
    } catch (_) {
      this.finishShare(visit, '');
    }
  },
  onShareAppMessage() {
    if (!this.mayShare() || this.data.busy || this.data.saving) return sharing.card();
    return sharing.card(this.data.post, this.id, this.data.shareCover);
  },
  openOffer() {
    if (this.data.post?.canOpenOffer) wx.navigateTo({url:'/pages/compose/index?offerFor=' + encodeURIComponent(this.id)});
  },
  askMeal() {
    if (this.sessionChanged()) return;
    const post = this.data.post;
    if (!post || (!this.data.sample && !this.data.canChat)) return;
    const query = [
      this.data.sample ? 'sample=1' : '',
      'postId=' + encodeURIComponent(this.id || ''),
      'title=' + encodeURIComponent(post.title || '')
    ].filter(Boolean).join('&');
    wx.navigateTo({ url: '/pages/chat/index?' + query });
  },
  pickSlot(e) {
    const slot = e.currentTarget.dataset.slot;
    if (!this.data.saving && this.data.bookSlots?.some(item => item.id === slot)) this.setData({ bookSlot: slot });
  },
  changeQty(e) {
    const {bookMax, bookQty, post, saving} = this.data;
    const delta = Number(e.currentTarget.dataset.delta);
    if (!post || saving || !bookMax || ![-1,1].includes(delta)) return;
    const qty = Math.min(bookMax, Math.max(1, bookQty + delta));
    this.setData({bookQty:qty, bookTotal:yuan(post.offer?.unitPriceFen * qty)});
  },
  async bookManual() {
    if (this.sessionChanged()) return;
    const post = this.data.post;
    if (!post || this.data.busy || this.data.saving || post.category !== 'meal' || post.status !== 'open') return;
    if (this.javaMode && cutoffReached(post)) {
      this.cancelShare();
      this.setData({canBook:false, canShare:false, sharePending:false, shareCover:'', serviceError:'这份餐食已截单。'});
      return;
    }
    const visit = this.visit;
    const slot = this.data.bookSlot;
    const qty = this.data.bookQty;
    if (slot !== 'lunch' && slot !== 'dinner') return toast('请选择餐别');
    if (post.offer && (!post.offer.slots.includes(slot) || qty < 1 || qty > this.data.bookMax)) return toast('请重新选择餐别和份数');
    if (this.data.sample) {
      stage({
        mode: 'demo',
        draft: demoDraft({ slot, qty, source: 'manual' }),
        text: '这是演示草稿，还没有扣库存。确认后只会提示演示订单。'
      });
      wx.navigateTo({ url: '/pages/chat/index?sample=1&handoff=1' });
      return;
    }
    const offerId = offerIdFor(post);
    if (!offerId) return toast('这份餐食还没有供应编号，不能手动预订');
    if (!this.data.canBook || !post.offer) return;
    const payload = JSON.stringify({ offerId, slot, qty });
    if (this.manualPayload !== payload || !this.manualKey) {
      this.manualPayload = payload;
      this.manualKey = uuid();
    }
    this.setData({ saving: true });
    const requestKey = this.manualKey;
    let opening = false;
    try {
      const draft = await java.createDraft({ offerId, slot, qty }, requestKey);
      if (visit !== this.visit) return;
      if (!matchesSelection(draft, post.offer, slot, qty)) {
        this.manualKey = null;
        this.setData({canBook:false, serviceError:'草稿已过期或餐食信息有变，请刷新后重新核对。'});
        return;
      }
      stage({ mode: 'real', draft, text: '请核对这份手动草稿。草稿还没有扣库存，只有点确认才会提交。' });
      wx.navigateTo({
        url: '/pages/chat/index?handoff=1',
        // 同一次重试复用键。成功进入核对页后，再订同款必须创建新的草稿。
        success: () => { if (this.manualKey === requestKey) this.manualKey = null; },
        fail: () => {
          if (visit !== this.visit) return;
          stage(null);
          this.setData({saving:false});
          toast('暂时无法打开预订核对页，请重试。');
        }
      });
      opening = true;
    } catch (e) {
      this.actionError(e, visit);
    } finally {
      if (!opening && visit === this.visit) this.setData({ saving: false });
    }
  }
});
