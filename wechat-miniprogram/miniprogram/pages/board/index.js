const { api, categories, decorate, message } = require('../../ui');
const samples = require('../../samples');
const java = require('../../java-client');
const { yuan, slotLabel } = require('../../chat-model');
const filtersUI = require('../../post-filters');
const events = require('../../client-events');
const config = require('../../config');
const pageRequest = { redirectOnMembership: false };
Page({
  data: { canChat:false, filterOpen:false, keyboardInset:0, quickDates:[], filterSummary:'', filterError:'', form:filtersUI.emptyFilters(), tabs: [{ id: '', name: '全部' }, ...categories], category: '', mine: false, items: [], next: '', busy: false, admin: false, admitted: false, error: '', sample: false },
  onLoad(params) { this.source = params.source === 'invite' ? 'invite' : 'direct'; this.setData({ mine: params.tab === 'mine', sample: params.sample === '1' && samples.available() }); },
  onShow() {
    this.viewEvent = this.viewEvent || 'pending';
    return this.reload();
  },
  onHide() {
    this.viewEvent = null;
    this.version++;
    this.closeFilters();
    this.setData({ items: [], admin: false, admitted: false, canChat:false, next: '', error: '', menuOnly: false, serviceNote: '' });
  },
  onUnload() { this.viewEvent = null; this.version++; },
  async reload() {
    const v = this.version = (this.version || 0) + 1;
    this.completedCursors = new Set();
    this.setData({ items: [], next: '', busy:true, admin:false, admitted:false, canChat:false, menuOnly:false, serviceNote:'', error:'' });
    if (wx.setNavigationBarTitle) wx.setNavigationBarTitle({ title: this.data.mine ? '我的发布' : '邻里集' });
    try {
      if (this.data.sample) {
        if (!samples.available()) throw new Error('请重新进入小区大厅');
        this.setData({ admitted: true });
        await this.fetchPage(v, '');
        return;
      }
      const profile = await api('session', {}, pageRequest);
      if (v !== this.version)
        return;
      if (profile.status !== 'approved') {
        this.setData({ admin: false, admitted: false });
        wx.reLaunch({ url: config.env ? '/pages/gate/index' : '/pages/resident/index?source=' + this.source });
        return;
      }
      this.setData({admin:!!profile.admin, admitted:true, javaMode:!config.env, testMember:java.identity()?.method === 'dev',
        canChat:!config.env && (profile.allowedActions || []).includes('chat.send')});
      await this.fetchPage(v, '');
      if (v === this.version && this.viewEvent === 'pending' && !this.data.mine && !config.env
          && (!this.data.serviceNote || this.data.menuOnly)) {
        this.viewEvent = 'recorded';
        events.track('board_view');
      }
    } catch (e) {
      this.handleLoadError(v, e);
    } finally {
      if (v === this.version)
        this.setData({ busy: false });
    }
  },
  handleLoadError(v, err) {
    if (v !== this.version) return;
    const error = message(err);
    if (err.status === 401 || err.status === 403 || err.code === 'SESSION' || err.code === 'MEMBERSHIP') {
      this.closeFilters();
      this.setData({ error, items: [], next: '', admin: false, admitted: false, canChat:false, menuOnly: false, serviceNote: '' });
      if (err.code === 'MEMBERSHIP' && config.env) wx.reLaunch({ url: '/pages/gate/index' });
    } else {
      this.setData({ error });
    }
  },
  async fetchPage(v, cursor, skipped = new Set()) {
    const filters = { mine: this.data.mine, category: this.data.category, cursor, ...this.appliedQuery };
    let r;
    let menuOnly = !!(cursor && this.data.menuOnly);
    if (!menuOnly) {
      try {
        r = this.data.sample ? samples.feed(filters) : await api('feed', filters, pageRequest);
      } catch (err) {
        if (v !== this.version) return;
        if (cursor || this.data.sample || config.env || ![404,405,501].includes(err.status)) throw err;
        const showMenu = !filters.mine && (!filters.category || filters.category === 'meal');
        this.setData({ serviceNote: showMenu ? '帖子服务暂未开放，可先查看小区餐食。' : '帖子服务暂未开放，请稍后刷新。' });
        if (!showMenu) return;
        menuOnly = true;
      }
    }
    if (v !== this.version) return;
    let batch;
    if (menuOnly) {
      const page = await java.listOffers(cursor, filters.date);
      if (v !== this.version) return;
      r = { next: page.nextCursor || '' };
      batch = page.items.filter(o => filtersUI.matches({price:o.unitPriceFen / 100,day:o.serviceDate,mealSlots:o.slots}, filters)).map(o => ({ id:o.offerId, offerId:o.offerId, title:o.title, category:'meal',
        categoryName:'邻里餐食', priceLabel:yuan(o.unitPriceFen) + ' / 份', day:o.serviceDate,
        statusLabel:o.slots.map(slotLabel).join('、'), timeLabel:'余 ' + o.remainingQty + ' 份', pickupNote:o.pickupNote }));
      this.setData({menuOnly:true});
    } else {
      batch = r.items.filter(post => filtersUI.matches(post, filters)).map(decorate);
    }
    const seen = new Set(this.data.items.map(item => item.id));
    const fresh = [];
    for (const item of batch) {
      if (seen.has(item.id)) continue;
      seen.add(item.id);
      fresh.push(item);
    }
    const loop = r.next && (r.next === cursor || skipped.has(r.next) || this.completedCursors.has(r.next));
    if (!loop && !fresh.length && r.next && this.data.filterSummary) {
      skipped.add(r.next);
      return this.fetchPage(v, r.next, skipped);
    }
    if (cursor) this.completedCursors.add(cursor);
    for (const token of skipped) this.completedCursors.add(token);
    const patch = { next:loop ? '' : r.next, error:loop ? '列表分页已更新，请刷新后继续查看。' : '' };
    if (!this.data.items.length) { this.setData({...patch, items:fresh}); return; }
    const start = this.data.items.length;
    fresh.forEach((item, index) => { patch['items[' + (start + index) + ']'] = item; });
    this.setData(patch);
  },
  async more() {
    if (this.data.busy || !this.data.next)
      return;
    const v = this.version;
    this.setData({ busy: true });
    try {
      await this.fetchPage(v, this.data.next);
    } catch (e) {
      this.handleLoadError(v, e);
    } finally {
      if (v === this.version)
        this.setData({ busy: false });
    }
  },
  setCategory(category) {
    const form = this.savedFilters?.[category] || filtersUI.emptyFilters();
    this.appliedQuery = filtersUI.queryFor(category, form);
    this.setData({ category, form:{...form}, filterOpen:false, keyboardInset:0, filterError:'',
      filterSummary:filtersUI.summary(category, form), types:filtersUI.choices(category), dateLabel:filtersUI.dateLabels[category] || '' });
  },
  selectCategory(category) {
    this.setCategory(category);
    return this.reload();
  },
  filter(e) { return this.selectCategory(e.currentTarget.dataset.id); },
  toggleFilters() {
    if (this.data.filterOpen) return this.closeFilters();
    const category = this.data.category;
    if (!category) return;
    const saved = this.savedFilters?.[category] || filtersUI.emptyFilters();
    const nowInShanghai = Date.now() + 8 * 3600000;
    const day = offset => new Date(nowInShanghai + offset * 86400000).toISOString().slice(0,10);
    this.sheetWindowHeight = wx.getWindowInfo?.().windowHeight || 0;
    this.keyboardHeight = 0;
    this.setData({
      filterOpen:true, form:{...saved}, filterError:'', keyboardInset:0,
      sheetTitle:categories.find(item => item.id === category).name + '筛选',
      quickDates:[{label:'不限',value:''},{label:'今天',value:day(0)},{label:'明天',value:day(1)}]
    });
  },
  closeFilters() {
    if (!this.data.filterOpen) return;
    this.keyboardHeight = 0;
    this.setData({filterOpen:false, filterError:'', keyboardInset:0});
  },
  resetFilterDraft() {
    this.setData({form:filtersUI.emptyFilters(), filterError:''});
  },
  pickFilterDate(e) {
    this.setData({form:{...this.data.form, date:e.currentTarget.dataset.value}});
  },
  filterKeyboardChange(e) {
    if (!this.data.filterOpen) return;
    this.keyboardHeight = Math.max(0, Number(e.detail.height) || 0);
    this.updateSheetInset(wx.getWindowInfo?.().windowHeight);
  },
  onResize(e) {
    if (this.data.filterOpen) this.updateSheetInset(e.size.windowHeight);
  },
  updateSheetInset(windowHeight) {
    const resizedBy = windowHeight ? Math.max(0, this.sheetWindowHeight - windowHeight) : 0;
    const inset = Math.max(0, this.keyboardHeight - resizedBy);
    if (inset !== this.data.keyboardInset) this.setData({keyboardInset:inset});
  },
  editFilter(e) {
    const field = e.currentTarget.dataset.field;
    this.setData({form:{...this.data.form, [field]:e.detail.value}, filterError:''});
  },
  pickFilterType(e) { this.setData({form:{...this.data.form, type:e.currentTarget.dataset.id}}); },
  applyFilters() {
    const {category,form} = this.data;
    try { filtersUI.queryFor(category,form); }
    catch (error) { this.setData({filterError:error.message}); return; }
    this.savedFilters = {...this.savedFilters, [category]:{...form}};
    return this.selectCategory(category);
  },
  clearFilters() {
    if (this.savedFilters) delete this.savedFilters[this.data.category];
    return this.selectCategory(this.data.category);
  },
  section(e) {
    const mine = e.currentTarget.dataset.tab === 'mine';
    if (mine === this.data.mine) return;
    if (this.viewEvent) this.viewEvent = 'pending';
    this.setData({ mine });
    wx.pageScrollTo({ scrollTop: 0, duration: 0 });
    return this.selectCategory('');
  },
  open(e) {
    const id = encodeURIComponent(e.currentTarget.dataset.id);
    wx.navigateTo({ url: this.data.menuOnly ? '/pages/resident/index?offerId=' + id
      : '/pages/detail/index?id=' + id + (this.data.sample ? '&sample=1' : '') });
  },
  openAccount() { if (java.isLoggedIn()) wx.navigateTo({url:'/pages/account/index'}); },
  openResident() { wx.navigateTo({ url: '/pages/resident/index' }); },
  openOrders() {
    if (this.data.admitted && !this.data.sample) wx.navigateTo({ url: '/pages/orders/index' });
  },
  openRankings() {
    if (this.data.admitted && !this.data.sample && !config.env && java.isLoggedIn())
      wx.navigateTo({url:'/pages/rankings/index'});
  },
  openHelper() {
    if (this.data.sample || (this.data.admitted && this.data.canChat))
      wx.navigateTo({url:'/pages/chat/index' + (this.data.sample ? '?sample=1' : '')});
  },
  openRules() {
    if (this.data.admitted && this.data.canChat && !this.data.sample)
      wx.navigateTo({url:'/pages/chat/index?topic=rules'});
  },
  compose() { wx.navigateTo({ url: '/pages/compose/index' + (this.data.sample ? '?sample=1' : '') }); },
  onShareAppMessage() {
    return { title: '邀请你加入邻里集', path: '/pages/gate/index?source=invite', imageUrl: '/assets/share.png' };
  },
  manage() {
    if (this.data.admin || this.data.sample)
      wx.navigateTo({ url: '/pages/admin/index' + (this.data.sample ? '?sample=1' : '') });
  },
  onPullDownRefresh() {
    if (this.data.filterOpen) return wx.stopPullDownRefresh();
    return this.reload().finally(() => wx.stopPullDownRefresh());
  }
});
