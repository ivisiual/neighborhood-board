const java = require('../../java-client');
const { stage, yuan, slotLabel, uuid } = require('../../chat-model');

const labels = { new: '申请加入小区', pending: '入区申请待审核', approved: '已通过住户审核',
  rejected: '请重新提交入区申请', revoked: '住户资格已撤销' };

function accessLost(err) {
  return err.status === 401 || err.status === 403 || ['SESSION','MEMBER_REVOKED','MEMBER_PENDING'].includes(err.code);
}

// 接口的截单时间带时区。所有住户都按北京时间核对截单，不受设备时区影响。
function cutoffLabel(timestamp) {
  const instant = Date.parse(timestamp);
  if (!Number.isFinite(instant)) return '';
  return new Date(instant + 8 * 3600000).toISOString().slice(0, 16).replace('T', ' ');
}

Page({
  data: {
    status: 'loading', title: '正在查询住户资格', nickname: '', building: '', error: '', busy: false,
    preview: false, canPreview: false, canChat: false, canBook: false, serviceDate: '',
    servicesOpen: false, pickupOpen: false, pickup: [], pickupNext: '',
    maxQty: 0, totalLabel: '', bookingError: '', preparingDraft: false,
    offers: [], next: '', selected: null, slots: [], slotIndex: 0, qty: 1
  },
  onLoad(params) {
    this.visit = {};
    this.session = java.sessionVersion();
    this.focusOffer = params.preview === '1' ? '' : params.offerId || '';
    this.source = params.source === 'invite' ? 'invite' : 'direct';
    this.sharedPost = this.source === 'invite' && params.preview !== '1' && !this.focusOffer
      ? require('../../post-share').detailPath(params.postId) : '';
    this.reader = params.preview === '1' ? null : java;
    this.previewAllowed = params.preview === '1' && java.consumePreview();
    this.setData({ singleOffer:!!this.focusOffer, canPreview: java.canPreview(), localTestResident: java.identity()?.method === 'dev', preview: params.preview === '1' });
  },
  previewResident() {
    if (java.requestPreview()) wx.navigateTo({ url: '/pages/resident/index?preview=1' });
  },
  onShow() {
    const session = java.sessionVersion();
    if (this.session !== session) {
      this.session = session;
      this.attempt = null;
      this.sharedPost = '';
      this.visit = null;
      if (this.data.preview) {
        this.reader = null;
        this.previewAllowed = false;
      }
      this.setData({nickname:'', building:'', serviceDate:'', servicesOpen:false,
        localTestResident:java.identity()?.method === 'dev'});
    }
    // 返回时需要重新核对资格和库存，之前访问的慢请求不能接管本次页面。
    if (!this.visit) {
      this.visit = {};
      this.setData({busy:false, preparingDraft:false});
    }
    return this.refresh();
  },
  onHide() { this.visit = null; },
  onUnload() { this.visit = null; },
  profile(me) {
    if (!Object.prototype.hasOwnProperty.call(labels, me.status)) throw Error('住户状态暂时无法识别，请刷新。');
    const actions = me.allowedActions || [];
    const realMember = me.status === 'approved' && !this.data.preview;
    this.setData({ status: me.status, title: this.data.preview ? '测试住户预览' : labels[me.status],
      nickname: me.nickname || this.data.nickname, canChat: realMember && actions.includes('chat.send'),
      canBook: realMember && actions.includes('drafts.create') });
    // 待审期间不读原帖。通过审核后由详情页再次按当前住户身份读取。
    if (realMember && this.sharedPost) {
      const visit = this.visit;
      wx.reLaunch({url:this.sharedPost, fail:() => {
        if (this.visit === visit) this.setData({error:'暂时无法打开分享的帖子，请刷新重试。'});
      }});
      return true;
    }
  },
  readFailed(err) {
    if (!this.visit) return;
    if (accessLost(err)) {
      this.attempt = null;
      if (this.data.preview) this.reader = null;
      this.setData({status:'loading',title:this.data.preview?'预览已过期，请刷新':'请刷新住户资格',
        canBook:false,canChat:false,selected:null,offers:[],next:'',pickup:[],pickupNext:'',pickupOpen:false,servicesOpen:false,
        slots:[],slotIndex:0,qty:1,maxQty:0,totalLabel:'',bookingError:''});
    } else if (this.data.status === 'loading') {
      this.setData({ title: '查询住户资格失败' });
    }
    this.setData({ error: err.message });
  },
  async refresh() {
    const visit = this.visit;
    if (this.data.busy || !visit) return;
    this.setData({ status: 'loading', title: '正在查询住户资格', pickupOpen: false, pickup: [], pickupNext: '', canBook: false, canChat: false, busy: true, error: '', bookingError:'', offers: [], next: '', selected: null });
    try {
      if (this.data.preview && !this.previewAllowed) throw Error('请在开发者工具中点选只读预览。');
      if (this.data.preview && !this.reader) {
        const reader = await java.openPreview();
        if (this.visit !== visit) return;
        this.reader = reader;
      }
      const me = await this.reader.getMe();
      if (this.visit !== visit) return;
      if (this.profile(me)) return;
      if (me.status === 'approved') {
        if (this.focusOffer) {
          const row = await require('../../resident-board').offer(this.focusOffer);
          if (this.visit !== visit) return;
          const item = this.offerView(row);
          this.setData({offers:[item], singleOffer:true});
          if (this.data.canBook && row.remainingQty > 0 && row.slots.length) {
            this.startSelection(item);
          }
        } else await this.loadOffers('');
      }
    } catch (err) {
      if (this.visit === visit) this.readFailed(err);
    } finally { if (this.visit === visit) this.setData({ busy: false }); }
  },
  input(e) {
    const field = e.currentTarget.dataset.field;
    if (field === 'nickname' || field === 'building') this.setData({ [field]: e.detail.value });
  },
  async apply() {
    const visit = this.visit;
    if (!visit || this.data.preview || this.data.busy || !['new','rejected'].includes(this.data.status)) return;
    const nickname = this.data.nickname.trim(), building = this.data.building.trim();
    if (!nickname) { this.setData({ error: '请填写小区群昵称。' }); return; }
    const body = { nickname, source: this.source };
    if (building) body.building = building;
    this.setData({ busy: true, error: '' });
    try {
      const me = await java.applyMembership(body);
      if (this.visit === visit) this.profile(me);
    } catch (err) {
      if (this.visit !== visit || err.code === 'SESSION' || err.status === 401) return;
      // A lost reply or another device may leave an already-submitted application.
      try {
        const me = await java.getMe();
        if (this.visit !== visit) return;
        if (this.profile(me)) return;
        if (me.status === 'approved') await this.loadOffers('');
        if (me.status === 'pending' || me.status === 'approved') return;
      } catch (_) { /* Keep the original application error available for retry. */ }
      if (this.visit === visit) this.setData({ error: err.message });
    } finally { if (this.visit === visit) this.setData({ busy: false }); }
  },
  async loadOffers(cursor) {
    const visit = this.visit;
    const result = await this.reader.listOffers(cursor, this.data.serviceDate);
    if (this.visit !== visit) return;
    const batch = result.items.map(item => this.offerView(item));
    this.setData({ offers: cursor ? this.data.offers.concat(batch) : batch, next: result.nextCursor || '' });
  },
  offerView(item) {
    return {...item, price:yuan(item.unitPriceFen), slotNames:item.slots.map(slotLabel).join('、'), cutoffLabel:cutoffLabel(item.cutoffAt)};
  },
  toggleServices() {
    if (this.data.busy || this.data.status !== 'approved') return;
    this.setData({servicesOpen:!this.data.servicesOpen, pickupOpen:false, pickup:[], pickupNext:''});
  },
  openAccount() { if (!this.data.preview) wx.navigateTo({url:'/pages/account/index'}); },
  openRankings() {
    if (!this.data.preview && this.data.status === 'approved' && java.isLoggedIn())
      wx.navigateTo({url:'/pages/rankings/index'});
  },
  openBoard() {
    const pages = getCurrentPages();
    if (pages[pages.length - 2]?.route === 'pages/board/index') wx.navigateBack();
    else wx.redirectTo({url:'/pages/board/index'});
  },
  showMenu() { this.focusOffer = ''; this.setData({singleOffer:false}); return this.refresh(); },
  async selectDate(event) {
    const day = event.detail.value || '';
    if (day === this.data.serviceDate || this.data.busy || this.data.status !== 'approved') return;
    this.setData({ serviceDate: day, next: '', offers: [], selected: null });
    return this.refresh();
  },
  clearDate() { return this.selectDate({ detail: { value: '' } }); },
  async pickupPoints(event) {
    const visit = this.visit;
    if (!visit || this.data.busy || this.data.status !== 'approved') return;
    const more = event.currentTarget.dataset.more;
    if (!more && this.data.pickupOpen) {
      this.setData({ pickupOpen: false, pickup: [], pickupNext: '' });
      return;
    }
    if (more && !this.data.pickupNext) return;
    this.setData({ busy: true, error: '' });
    try {
      const result = await this.reader.listPickup(more ? this.data.pickupNext : '');
      if (this.visit === visit) this.setData({ pickupOpen: true, pickup: more ? this.data.pickup.concat(result.items) : result.items,
        pickupNext: result.nextCursor || '' });
    } catch (err) {
      if (this.visit === visit) this.readFailed(err);
    } finally { if (this.visit === visit) this.setData({ busy: false }); }
  },
  async more() {
    const visit = this.visit;
    if (!visit || this.data.busy || !this.data.next || this.data.status !== 'approved') return;
    this.setData({ busy: true, error: '' });
    try { await this.loadOffers(this.data.next); }
    catch (err) {
      if (this.visit === visit) this.readFailed(err);
    }
    finally { if (this.visit === visit) this.setData({ busy: false }); }
  },
  openChat() {
    if (this.data.canChat) wx.navigateTo({ url: '/pages/chat/index' });
  },
  openOrders() {
    if (!this.data.preview && this.data.status === 'approved') wx.navigateTo({ url: '/pages/orders/index' });
  },
  selectOffer(e) {
    if (this.data.busy || !this.data.canBook) return;
    const selected = this.data.offers.find(item => item.offerId === e.currentTarget.dataset.id);
    if (!selected || !selected.slots.length || selected.remainingQty < 1) return;
    this.startSelection(selected);
  },
  startSelection(selected) {
    this.setData({selected, slots:selected.slots.map(slotLabel), slotIndex:0, qty:1,
      maxQty:Math.min(5,selected.remainingQty), totalLabel:yuan(selected.unitPriceFen), bookingError:'', error:''});
  },
  chooseSlot(e) {
    const index = Number(e.detail.value);
    if (!this.data.busy && this.data.selected?.slots[index]) this.setData({slotIndex:index, bookingError:''});
  },
  changeQty(e) {
    const {selected, maxQty, busy} = this.data;
    const delta = Number(e.currentTarget.dataset.delta);
    if (!selected || busy || ![-1,1].includes(delta)) return;
    const qty = Math.max(1, Math.min(maxQty, this.data.qty + delta));
    this.setData({qty, totalLabel:yuan(selected.unitPriceFen * qty), bookingError:''});
  },
  async book() {
    const visit = this.visit;
    const { selected, slotIndex, qty, status, busy } = this.data;
    if (!visit || visit.handoff || !selected || !selected.slots[slotIndex] || !this.data.canBook || status !== 'approved' || busy) return;
    const body = { offerId: selected.offerId, slot: selected.slots[slotIndex], qty };
    const payload = JSON.stringify(body);
    if (!this.attempt || this.attempt.payload !== payload) this.attempt = { payload, key: uuid() };
    this.setData({ busy: true, preparingDraft:true, error: '', bookingError:'' });
    try {
      const draft = await java.createDraft(body, this.attempt.key);
      if (this.visit !== visit) return;
      stage({ mode:'real', draft });
      const attempt = this.attempt;
      visit.handoff = true;
      wx.navigateTo({
        url:'/pages/chat/index?handoff=1',
        success:() => { if (this.attempt === attempt) this.attempt = null; },
        fail:() => {
          if (this.visit !== visit) return;
          visit.handoff = false;
          this.setData({bookingError:'暂时无法打开预订核对页，请重试。'});
        }
      });
    } catch (err) {
      if (this.visit !== visit) return;
      visit.handoff = false;
      if (err.code === 'FEATURE_DISABLED') {
        this.setData({ canBook:false, selected:null, error:err.message });
      } else if (accessLost(err)) {
        this.readFailed(err);
      } else if (['OUT_OF_STOCK','TERMS_CHANGED','OFFER_UNAVAILABLE','OFFER_CLOSED'].includes(err.code)) {
        this.attempt = null;
        this.setData({selected:null, error:err.message || '餐食信息已更新，请刷新菜单。'});
      } else {
        this.setData({bookingError:err.message || '暂时无法读取预订草稿，请重试。'});
      }
    } finally { if (this.visit === visit) this.setData({ busy:false, preparingDraft:false }); }
  }
});
