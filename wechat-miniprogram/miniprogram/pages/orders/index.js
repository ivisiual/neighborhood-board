const java = require('../../java-client');
const { viewOrder } = require('../../chat-model');

Page({
  data: { side: 'buyer', items: [], next: '', busy: true, restricted: false, error: '', visibleOrderNumber:'' },
  onShow() { return this.reload(); },
  onHide() {
    this.revision++;
    this.setData({ items: [], next: '', busy: true, restricted: false, error: '', visibleOrderNumber:'' });
  },
  onUnload() { this.revision++; },
  onPullDownRefresh() { return this.reload().finally(() => wx.stopPullDownRefresh()); },
  switchSide(event) {
    const side = event.currentTarget.dataset.side;
    if (!['buyer', 'seller'].includes(side) || side === this.data.side) return;
    if (wx.pageScrollTo) wx.pageScrollTo({ scrollTop: 0, duration: 0 });
    return this.startList(side);
  },
  reload() { return this.startList(this.data.side); },
  startList(side) {
    this.revision = (this.revision || 0) + 1;
    this.setData({ side, items: [], next: '', busy: true, error: '', restricted: false, visibleOrderNumber:'' });
    return this.loadPage('');
  },
  more() {
    if (this.data.next && !this.data.busy) return this.loadPage(this.data.next);
  },
  openResident() {
    if (this.data.side === 'seller' && !this.data.restricted) return;
    if (this.data.busy || this.data.error || this.data.items.length || this.data.next) return;
    const stack = typeof getCurrentPages === 'function' ? getCurrentPages() : [];
    const previous = stack[stack.length - 2];
    if (previous?.route === 'pages/resident/index' && !previous.data.preview && !previous.data.singleOffer) {
      wx.navigateBack();
    } else {
      wx.redirectTo({ url: '/pages/resident/index' });
    }
  },
  copyOrderNumber(event) {
    const id = event.currentTarget.dataset.id;
    const revision = this.revision;
    wx.setClipboardData({ data:id, fail:() => {
      if (this.revision === revision) this.setData({visibleOrderNumber:id});
    } });
  },
  async loadPage(cursor) {
    const revision = this.revision;
    this.setData({ busy: true, error: '' });
    try {
      if (!cursor) {
        const me = await java.getMe();
        if (this.revision !== revision) return;
        if (me.status !== 'approved') {
          this.setData({ restricted: true });
          return;
        }
      }
      const page = this.data.side === 'seller'
        ? await java.listSellerOrders(cursor) : await java.listOrders(undefined, cursor);
      if (this.revision !== revision) return;
      const seen = new Set(this.data.items.map(order => order.orderId));
      const patch = { next: page.nextCursor || '' };
      let index = this.data.items.length;
      for (const order of page.items) {
        if (seen.has(order.orderId)) continue;
        seen.add(order.orderId);
        patch['items[' + index++ + ']'] = { ...viewOrder(order), tail: order.orderId.slice(-8) };
      }
      this.setData(patch);
    } catch (err) {
      if (this.revision !== revision) return;
      const restricted = err.status === 403 || ['MEMBER_REVOKED', 'MEMBER_PENDING'].includes(err.code);
      if (restricted || [401, 404].includes(err.status) || err.code === 'SESSION') {
        // 阻止旧的复制失败回调在撤权后恢复单号。
        this.revision++;
        this.setData({ items: [], next: '', visibleOrderNumber: '', busy: false, restricted });
      }
      if (!restricted) this.setData({ error: err.message || '订单加载失败，请重试。' });
    } finally {
      if (this.revision === revision) this.setData({ busy: false });
    }
  }
});
