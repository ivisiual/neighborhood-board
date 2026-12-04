const java = require('../../java-client');
const { viewOrder } = require('../../chat-model');

Page({
  data: { items: [], next: '', busy: true, restricted: false, error: '' },
  onShow() { return this.reload(); },
  onHide() {
    this.revision++;
    this.setData({ items: [], next: '', busy: true, restricted: false, error: '' });
  },
  onUnload() { this.revision++; },
  onPullDownRefresh() { return this.reload().finally(() => wx.stopPullDownRefresh()); },
  reload() {
    this.revision = (this.revision || 0) + 1;
    this.setData({ items: [], next: '', restricted: false });
    return this.loadPage('');
  },
  more() {
    if (this.data.next && !this.data.busy) return this.loadPage(this.data.next);
  },
  openResident() {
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
    wx.setClipboardData({ data: event.currentTarget.dataset.id });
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
      const page = await java.listOrders(undefined, cursor);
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
      if (err.status === 403) this.setData({ items: [], next: '', restricted: true });
      else {
        if (err.status === 401 || err.code === 'SESSION') this.setData({ items: [], next: '' });
        this.setData({ error: err.message || '订单加载失败，请重试。' });
      }
    } finally {
      if (this.revision === revision) this.setData({ busy: false });
    }
  }
});
