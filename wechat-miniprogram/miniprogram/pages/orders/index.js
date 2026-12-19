const java = require('../../java-client');
const { viewOrder, uuid } = require('../../chat-model');

const closed = { expanded: '', detail: null, reading: false, saving: false, detailError: '', detailNote: '' };
const actors = { buyer: '买家', seller: '供餐者', admin: '管理员' };
const states = { SUBMITTED: '提交订单', CANCELLED: '取消订单', COMPLETED: '登记已取餐' };

function beijing(value) {
  const time = Date.parse(value);
  if (!Number.isFinite(time)) return '暂无记录';
  return new Date(time + 8 * 3600000).toISOString().slice(0, 16).replace('T', ' ');
}

function summary(row) {
  const {history, ...order} = row;
  return { ...viewOrder(order), tail: row.orderId.slice(-8) };
}

function presentDetail(row, side) {
  return {
    ...summary(row),
    createdLabel: beijing(row.createdAt), cutoffLabel: beijing(row.cutoffAt),
    sourceLabel: row.source === 'agent' ? '邻里小帮手' : row.source === 'manual' ? '手动预订' : '',
    action: row.status === 'SUBMITTED' ? (side === 'buyer' ? 'cancel' : 'complete') : '',
    steps: row.history.map((item, index) => ({
      index, time: beijing(item.at), actor: actors[item.actorKind] || '系统', label: states[item.status] || '状态更新'
    }))
  };
}

function askConfirmation(detail) {
  const cancel = detail.action === 'cancel';
  const today = new Date(Date.now() + 8 * 3600000).toISOString().slice(0, 10);
  const early = !cancel && detail.serviceDate > today;
  const lines = [
    '供应日期 ' + detail.serviceDate + ' · ' + detail.slotLabel,
    detail.title + ' × ' + detail.qty + ' 份，' + detail.totalLine,
    '订单尾号 ' + detail.tail,
    cancel ? '取消后无法恢复，份数将退回库存。' :
      (early ? '尚未到供应日期。' : '') + '请核对日期和单号，仅在餐食已实际交给买家后登记。登记后无法撤销。'
  ];
  return new Promise(resolve => wx.showModal({
    title: cancel ? '确认取消订单？' : '确认已交餐？',
    content: lines.join('\n'), confirmText: cancel ? '确认取消' : '已交餐',
    cancelText: cancel ? '保留订单' : '暂不登记', confirmColor: cancel ? '#a04331' : '#275b40',
    success: result => resolve(result.confirm), fail: () => resolve(false)
  }));
}

Page({
  data: { ...closed, side: 'buyer', items: [], next: '', busy: true, restricted: false, error: '', visibleOrderNumber:'' },
  onShow() { return this.reload(); },
  onHide() {
    this.revision++;
    this.setData({ ...closed, items: [], next: '', busy: true, restricted: false, error: '', visibleOrderNumber:'' });
  },
  onUnload() { this.onHide(); this.attempts = null; },
  onPullDownRefresh() {
    // 二次确认和写后查回共用当前列表版本，不能在中途用旧列表覆盖结果。
    if (this.data.saving && this.current(this.revision)) return wx.stopPullDownRefresh();
    return this.reload().finally(() => wx.stopPullDownRefresh());
  },
  switchSide(event) {
    const side = event.currentTarget.dataset.side;
    if (this.data.saving || !['buyer', 'seller'].includes(side) || side === this.data.side) return;
    if (wx.pageScrollTo) wx.pageScrollTo({ scrollTop: 0, duration: 0 });
    return this.startList(side);
  },
  reload() { return this.startList(this.data.side); },
  startList(side) {
    this.revision = (this.revision || 0) + 1;
    const session = java.sessionVersion();
    if (this.session !== session || !this.attempts) this.attempts = new Map();
    this.session = session;
    this.readVersion = 0;
    this.setData({ ...closed, side, items: [], next: '', busy: true, error: '', restricted: false, visibleOrderNumber:'' });
    return this.loadPage('');
  },
  current(revision) {
    if (revision !== this.revision) return false;
    if (this.session === java.sessionVersion()) return true;
    this.clearOrders(false, '登录身份已变化，请重新加载订单。');
    return false;
  },
  clearOrders(restricted, error) {
    this.revision++;
    this.readVersion++;
    this.attempts = new Map();
    this.setData({ ...closed, items: [], next: '', visibleOrderNumber: '', busy: false, restricted, error });
  },
  accessDenied(err) {
    const restricted = err.status === 403 || ['MEMBER_REVOKED', 'MEMBER_PENDING'].includes(err.code);
    if (!restricted && ![401, 404, 410].includes(err.status) && err.code !== 'SESSION') return false;
    this.clearOrders(restricted, restricted ? '' : '订单已不可见或登录已过期，请重新加载。');
    return true;
  },
  toggleDetail(event) {
    const id = event.currentTarget.dataset.id;
    if (this.data.saving || !this.current(this.revision) || !this.data.items.some(row => row.orderId === id)) return;
    if (this.data.expanded === id) {
      this.readVersion++;
      this.setData(closed);
      return;
    }
    this.setData({ ...closed, expanded: id });
    return this.readDetail(id);
  },
  refreshDetail(event) {
    const id = event.currentTarget.dataset.id;
    if (id && id === this.data.expanded && !this.data.saving && !this.data.reading && this.current(this.revision))
      return this.readDetail(id);
  },
  syncOrder(row) {
    const index = this.data.items.findIndex(item => item.orderId === row.orderId);
    if (index < 0) return false;
    const old = this.data.items[index];
    // 读副本落后时，不能把已结束的订单还原成可操作状态。
    if ((old.status !== 'SUBMITTED' && row.status !== old.status) || row.version < old.version) return false;
    this.setData({ ['items[' + index + ']']: summary(row) });
    return true;
  },
  async readDetail(id, confirmed = false) {
    const revision = this.revision;
    const ticket = ++this.readVersion;
    const active = () => this.current(revision) && ticket === this.readVersion && id === this.data.expanded;
    const attemptId = this.data.side + ':' + id;
    const attempt = this.attempts.get(attemptId);
    this.setData({ reading: true, detail: null, detailError: '', detailNote: '' });
    try {
      const row = await java.getOrder(id);
      if (!active()) return;
      if (!row || row.orderId !== id || !Array.isArray(row.history) || !this.syncOrder(row)) throw Error('订单信息未同步');
      const detail = presentDetail(row, this.data.side);
      let detailNote = '';
      if (attempt) {
        if (row.status !== 'SUBMITTED') {
          this.attempts.delete(attemptId);
          detailNote = '已核对最新状态：' + detail.statusLabel;
        } else {
          detailNote = '当前仍为已提交。请核对后再操作。';
        }
      }
      this.setData({ detail, detailNote });
    } catch (err) {
      // 同一批列表内，即便已收起详情，撤权仍需立即清空整页。
      if (!this.current(revision)) return;
      if (!active() && [404, 410].includes(err.status)) return;
      if (this.accessDenied(err) || !active()) return;
      const detailError = confirmed ? '订单状态已更新，暂时无法读取操作记录。'
        : attempt ? '操作结果尚未确认，请先重新查询订单。' : '暂时无法读取订单详情，请重试。';
      this.setData({ detailError });
    } finally {
      if (active()) this.setData({ reading: false });
    }
  },
  async confirmAction(event) {
    const { detail, expanded, saving, reading, side } = this.data;
    const revision = this.revision;
    if (saving || reading || !detail || !this.current(revision)) return;
    const id = event.currentTarget.dataset.id;
    const action = side === 'buyer' ? 'cancel' : 'complete';
    if (id !== expanded || id !== detail.orderId || detail.status !== 'SUBMITTED' || detail.action !== action) return;
    this.setData({ saving: true });
    try {
      const confirmed = await askConfirmation(detail);
      if (!this.current(revision) || !confirmed || this.data.expanded !== id) return;
      // 以当前会话、角色与订单绑定幂等键。查回未确认前，绝不自动重发写请求。
      const attemptId = side + ':' + id;
      const key = this.attempts.get(attemptId) || uuid();
      this.attempts.set(attemptId, key);
      let updated = false;
      try {
        const row = action === 'cancel' ? await java.cancelOrder(id, key) : await java.completeOrder(id, key);
        if (!this.current(revision)) return;
        if (row?.orderId === id && ['CANCELLED', 'COMPLETED'].includes(row.status))
          updated = this.syncOrder(row);
      } catch (err) {
        if (!this.current(revision) || this.accessDenied(err)) return;
        // 冲突、断网和返回不完整均以详情查回为准。
      }
      await this.readDetail(id, updated);
    } finally {
      if (this.current(revision)) this.setData({ saving: false });
    }
  },
  more() {
    if (this.data.next && !this.data.busy && this.current(this.revision)) return this.loadPage(this.data.next);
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
    if (this.session !== undefined && (!this.current(revision) || !this.data.items.some(row => row.orderId === id))) return;
    wx.setClipboardData({ data:id, fail:() => {
      if (this.revision === revision && (this.session === undefined || this.current(revision))) this.setData({visibleOrderNumber:id});
    } });
  },
  async loadPage(cursor) {
    const revision = this.revision;
    this.setData({ busy: true, error: '' });
    try {
      if (!cursor) {
        const me = await java.getMe();
        if (!this.current(revision)) return;
        if (me.status !== 'approved') {
          this.clearOrders(true, '');
          return;
        }
      }
      const page = this.data.side === 'seller'
        ? await java.listSellerOrders(cursor) : await java.listOrders(undefined, cursor);
      if (!this.current(revision)) return;
      const seen = new Set(this.data.items.map(order => order.orderId));
      const patch = { next: page.nextCursor || '' };
      let index = this.data.items.length;
      for (const order of page.items) {
        if (seen.has(order.orderId)) continue;
        seen.add(order.orderId);
        patch['items[' + index++ + ']'] = summary(order);
      }
      this.setData(patch);
    } catch (err) {
      if (!this.current(revision)) return;
      if (!this.accessDenied(err)) this.setData({ error: err.message || '订单加载失败，请重试。' });
    } finally {
      if (this.revision === revision) this.setData({ busy: false });
    }
  }
});
