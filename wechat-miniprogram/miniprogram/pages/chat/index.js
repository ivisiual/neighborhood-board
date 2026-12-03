const samples = require('../../samples');
const java = require('../../java-client');
const {
  blankSession, outgoing, remember, demoReply, present, demoOrder, viewOrder, consume, uuid
} = require('../../chat-model');

function userTurn(text, messageId) {
  return { id: 'u-' + messageId, role: 'user', text, messageId };
}

Page({
  data: {
    mode: 'demo', canDemo: false, contextTitle: '', contextBook: '', turns: [], draft: '',
    sending: false, saving: false, error: '', canRetry: false, recoverIndex: -1,
    dropResponse: false, anchor: '', realStatus: '', canChat: false, canBook: false, accessError: ''
  },
  resetSession() {
    this.session = blankSession();
    this.confirmKeys = Object.create(null);
    this.epoch = (this.epoch || 0) + 1;
  },
  onLoad(params) {
    this.resetSession();
    this.openMine = params.view === 'orders';
    const sample = params.sample === '1' && samples.available();
    const title = params.title ? safeDecode(params.title) : '';
    this.setData({
      mode: sample ? 'demo' : 'real',
      canDemo: samples.available(),
      contextTitle: title,
      contextBook: title.indexOf('番茄牛腩') >= 0 ? '番茄牛腩饭，晚餐两份' : (title ? '我想预订' + title : ''),
      turns: [],
      draft: '',
      error: '',
      canRetry: false,
      recoverIndex: -1,
      dropResponse: false, realStatus: '', canChat: false, canBook: false, accessError: ''
    });
    if (wx.setNavigationBarTitle) wx.setNavigationBarTitle({ title: '邻里小帮手' });
    if (params.handoff === '1') this.applyHandoff();
  },
  onShow() {
    if (this.data.mode === 'real') return this.refreshAccess();
  },
  onUnload() { this.epoch += 1; },
  async refreshAccess() {
    const epoch = this.epoch;
    const revision = this.accessRevision = (this.accessRevision || 0) + 1;
    this.setData({ realStatus: 'loading', canChat: false, canBook: false, accessError: '' });
    try {
      const me = await java.getMe();
      if (this.epoch !== epoch || this.accessRevision !== revision) return;
      const actions = me.allowedActions || [];
      if (me.status !== 'approved') {
        this.resetSession();
        this.setData({ realStatus: 'restricted', turns: [], draft: '', error: '', canRetry: false, recoverIndex: -1 });
        return;
      }
      this.setData({ realStatus: 'approved', canChat: actions.includes('chat.send'), canBook: actions.includes('drafts.create') });
      if (this.openMine) {
        this.openMine = false;
        await this.listMine();
      }
    } catch (err) {
      if (this.epoch === epoch && this.accessRevision === revision)
        this.setData({ realStatus: 'error', accessError: err.message || '住户资格查询失败，请重试。' });
    }
  },
  applyHandoff() {
    const card = consume();
    if (!card || !card.draft) return;
    const demo = card.mode !== 'real';
    const reply = present({
      conversationId: uuid(),
      messageId: uuid(),
      kind: 'draft',
      text: card.text || (demo ? '这是演示草稿，还没有扣库存。' : '请核对这份手动草稿。草稿还没有扣库存，只有点确认才会提交。'),
      citations: [],
      draft: card.draft
    }, { demo });
    this.session.conversationId = reply.conversationId;
    this.setData({ mode: demo ? 'demo' : 'real', turns: [reply], anchor: 'thread-end' });
  },
  switchMode(e) {
    const mode = e.currentTarget.dataset.mode;
    if ((mode !== 'demo' && mode !== 'real') || mode === this.data.mode) return;
    if (mode === 'demo' && !this.data.canDemo) return;
    this.resetSession();
    this.openMine = false;
    this.setData({ mode, turns: [], draft: '', error: '', canRetry: false, recoverIndex: -1, dropResponse: false,
      realStatus: '', canChat: false, canBook: false, accessError: '' });
    if (mode === 'real') return this.refreshAccess();
  },
  edit(e) { this.setData({ draft: e.detail.value }); },
  toggleDrop() { this.setData({ dropResponse: !this.data.dropResponse }); },
  async send(e) {
    const preset = e && e.currentTarget && e.currentTarget.dataset ? e.currentTarget.dataset.text : '';
    const text = String(preset || (typeof e === 'string' ? e : this.data.draft) || '').trim();
    if (!text) {
      if (wx.showToast) wx.showToast({ title: '请填写消息', icon: 'none' });
      return;
    }
    if (this.sending || (this.data.mode === 'real' && !this.data.canChat)) return;
    this.sending = true;
    const epoch = this.epoch;
    const mode = this.data.mode;
    const body = outgoing(this.session, text);
    const turns = this.data.turns.slice();
    if (!turns.some(turn => turn.role === 'user' && turn.messageId === body.messageId))
      turns.push(userTurn(body.text, body.messageId));
    this.setData({ turns, draft: '', sending: true, error: '', canRetry: false, anchor: 'thread-end' });
    try {
      const reply = mode === 'demo'
        ? demoReply(this.session, body.text, Date.now(), this.data.contextTitle)
        : await java.sendMessage(body);
      if (this.epoch !== epoch) return;
      remember(this.session, reply);
      const view = present(reply, { demo: mode === 'demo' });
      const next = turns.slice();
      const existing = next.findIndex(turn => turn.role === 'assistant' && turn.messageId === view.messageId);
      if (existing >= 0) next[existing] = view;
      else next.push(view);
      this.setData({ turns: next, anchor: 'thread-end' });
    } catch (err) {
      if (this.epoch !== epoch) return;
      this.setData({ error: (err && err.message) || '真实服务连不上，请重试', canRetry: true });
      if (err && err.code === 'FEATURE_DISABLED') await this.refreshAccess();
    } finally {
      this.sending = false;
      this.setData({ sending: false });
    }
  },
  retry() {
    const pending = this.session && this.session.pending;
    if (!pending) return;
    return this.send(pending.text);
  },
  openResident() {
    wx.navigateTo({ url: '/pages/resident/index' });
  },
  quickOrders(e) {
    if (this.data.mode === 'demo') return this.send(e && e.currentTarget ? { currentTarget: { dataset: { text: '我的订单' } } } : '我的订单');
    return this.listMine();
  },
  async listMine() {
    if (this.sending || this.data.realStatus !== 'approved') return;
    this.sending = true;
    const epoch = this.epoch;
    this.setData({ sending: true, error: '', canRetry: false });
    try {
      const page = await java.listOrders();
      if (this.epoch !== epoch) return;
      const messageId = uuid();
      const reply = present({
        conversationId: this.session.conversationId || '',
        messageId,
        kind: 'orders',
        text: page && page.items && page.items.length ? '这是你的订单。' : '你还没有订单。',
        citations: [],
        orders: (page && page.items) || []
      }, { demo: false });
      this.setData({ turns: this.data.turns.concat([userTurn('我的订单', messageId), reply]), anchor: 'thread-end' });
    } catch (err) {
      if (this.epoch !== epoch) return;
      this.setData({ error: (err && err.message) || '订单查询失败，请重试', canRetry: false });
    } finally {
      this.sending = false;
      this.setData({ sending: false });
    }
  },
  async openCitation(e) {
    const index = Number(e.currentTarget.dataset.index);
    const citeIndex = Number(e.currentTarget.dataset.cite);
    const turns = this.data.turns.slice();
    const turn = turns[index];
    if (!turn || !turn.citations || !turn.citations[citeIndex]) return;
    const item = turn.citations[citeIndex];
    const citations = turn.citations.slice();
    if (item.opened) {
      citations[citeIndex] = { ...item, opened: false };
      turns[index] = { ...turn, citations };
      this.setData({ turns });
      return;
    }
    if (this.data.mode === 'demo') {
      citations[citeIndex] = { ...item, opened: true, body: item.quote, note: '演示原文' };
      turns[index] = { ...turn, citations };
      this.setData({ turns });
      return;
    }
    const epoch = this.epoch;
    this.setData({ saving: true, error: '' });
    try {
      const doc = await java.knowledge(item.docId, item.version);
      if (this.epoch !== epoch) return;
      const sections = doc && doc.sections || [];
      const section = sections.find(row => row.section === item.section) || sections[0];
      citations[citeIndex] = { ...item, opened: true, body: section ? section.text : item.quote, note: (doc && doc.title) || '', missing: false };
      turns[index] = { ...turn, citations };
      this.setData({ turns });
    } catch (err) {
      if (this.epoch !== epoch) return;
      const missing = err && err.status === 404;
      citations[citeIndex] = { ...item, opened: true, missing, body: missing ? '这条引用已撤回或当前不可见。' : '' };
      turns[index] = { ...turn, citations };
      this.setData({ turns, error: missing ? '' : ((err && err.message) || '引用打开失败，请重试') });
    } finally {
      this.setData({ saving: false });
    }
  },
  dropDraft(e) {
    const index = Number(e.currentTarget.dataset.index);
    const turns = this.data.turns.slice();
    const turn = turns[index];
    if (!turn || !turn.draft || turn.order) return;
    turns[index] = { ...turn, draft: null, text: turn.text + '\n已放弃这份草稿。库存没有变化。' };
    this.setData({ turns, error: '', recoverIndex: -1 });
  },
  async submitOrder(e) {
    const index = Number(e.currentTarget.dataset.index);
    const turns = this.data.turns.slice();
    const turn = turns[index];
    if (!turn || !turn.draft || turn.order || this.saving) return;
    if (this.data.mode === 'demo') {
      const order = viewOrder(demoOrder(turn.draft));
      this.session.orders.push(order);
      turns[index] = { ...turn, order, draft: { ...turn.draft, confirmed: true } };
      this.setData({ turns, error: '', recoverIndex: -1 });
      return;
    }
    const draftId = turn.draft.draftId;
    const origin = this.epoch;
    if (!this.data.realStatus) await this.refreshAccess();
    if (this.epoch !== origin || this.data.realStatus !== 'approved' || (!this.data.canBook && !this.confirmKeys[draftId])) return;
    if (!this.confirmKeys[draftId]) this.confirmKeys[draftId] = uuid();
    const epoch = this.epoch;
    const key = this.confirmKeys[draftId];
    this.saving = true;
    this.setData({ saving: true, error: '' });
    try {
      const order = await java.confirmDraft(draftId, key);
      if (this.epoch !== epoch) return;
      if (this.data.dropResponse) throw Object.assign(new Error('未收到确认结果。可以重试确认，或按草稿回查。同一笔订单不会重复创建。'), { code: 'DROPPED' });
      this.attachOrder(index, order);
    } catch (err) {
      if (this.epoch !== epoch) return;
      this.setData({ error: (err && err.message) || '确认失败，请重试', recoverIndex: index });
      if (err && err.code === 'FEATURE_DISABLED') await this.refreshAccess();
    } finally {
      this.saving = false;
      this.setData({ saving: false });
    }
  },
  async lookupOrder(e) {
    const index = Number(e.currentTarget.dataset.index);
    const turn = this.data.turns[index];
    if (!turn || !turn.draft) return;
    if (this.data.mode === 'demo') {
      const found = this.session.orders.find(order => order.draftId === turn.draft.draftId);
      if (!found) {
        this.setData({ error: '还没有演示订单。请先点确认。', recoverIndex: index });
        return;
      }
      this.attachOrder(index, found);
      return;
    }
    const epoch = this.epoch;
    const draftId = turn.draft.draftId;
    this.saving = true;
    this.setData({ saving: true, error: '' });
    try {
      const page = await java.listOrders(draftId);
      if (this.epoch !== epoch) return;
      const items = page && page.items || [];
      if (!items.length) {
        this.setData({ error: '还没有查到这笔订单。可使用原确认键重试。', recoverIndex: index });
        return;
      }
      this.attachOrder(index, items[0]);
      if (items.length > 1) this.setData({ error: '按草稿查到多笔订单，页面只展示第一笔。' });
    } catch (err) {
      if (this.epoch !== epoch) return;
      this.setData({ error: (err && err.message) || '回查失败，请重试', recoverIndex: index });
    } finally {
      this.saving = false;
      this.setData({ saving: false });
    }
  },
  attachOrder(index, order) {
    const turns = this.data.turns.slice();
    const turn = turns[index];
    if (!turn) return;
    turns[index] = { ...turn, order: viewOrder(order), draft: turn.draft ? { ...turn.draft, confirmed: true } : null };
    this.setData({ turns, error: '', recoverIndex: -1 });
  }
});

function safeDecode(value) {
  try { return decodeURIComponent(value); }
  catch (e) { return value; }
}
