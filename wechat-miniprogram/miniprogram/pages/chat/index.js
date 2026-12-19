const samples = require('../../samples');
const java = require('../../java-client');
const events = require('../../client-events');
const {
  yuan, blankSession, outgoing, remember, demoReply, present, demoOrder, viewOrder, consume, uuid, preferenceEditor
} = require('../../chat-model');

function userTurn(text, messageId) {
  return { id: 'u-' + messageId, role: 'user', text, messageId };
}

function activeReceipt(order) {
  return order && !order.demo && order.status === 'SUBMITTED';
}

// 按钮和助手回执共用同一条规则，保留消息位置，避免重新编号其他卡片。
function dropDraft(turns, index) {
  const turn = turns[index];
  if (!turn?.draft || turn.order || turn.orders?.length || turn.recovery) return false;
  turns[index] = { ...turn, draft: null, text: '已放弃这份草稿。库存没有变化。' };
  return true;
}

function receiptText(order) {
  return order.stale ? '这是一条历史记录，最新状态请查看「我的订单」。'
    : (order.demo ? '演示订单' : '订单') + order.statusLabel + '，详情见下方订单卡。';
}

Page({
  data: {
    mode: 'demo', canDemo: false, contextTitle: '', contextBook: '', turns: [], draft: '',
    streamText: '', streamStatus: '', sending: false, saving: false, error: '', canRetry: false, recoverIndex: -1,
    dropResponse: false, anchor: '', toolsOpen: false, booking: null, unseen: false, keyboard: 0, canSend: false,
    realStatus: '', canChat: false, canBook: false, accessError: '', preferenceEditor: null
  },
  stopStream() {
    const stream = this.stream;
    if (!stream) return;
    this.stream = null;
    stream.cancelled = true;
    clearTimeout(stream.timer);
    stream.timer = null;
    stream.fragments.length = 0;
    stream.finish?.();
    stream.abort?.();
  },
  beginStream() {
    const stream = {fragments:[], text:'', timer:null, lastPaint:0};
    this.stream = stream;
    const active = () => this.stream === stream && this.accountVersion === java.sessionVersion();
    // 只消费服务端已发的 delta。突发分块合并刷新，done 后最多再用十帧收尾。
    const interval = 40;
    const paint = () => {
      stream.timer = null;
      if (!active()) return stream.finish?.();
      const now = Date.now();
      const left = stream.fragments.length;
      if (!left) return stream.finish?.();
      const frames = stream.deadline ? Math.max(1, Math.ceil((stream.deadline-now)/interval)) : 10;
      const count = Math.ceil(left/frames);
      stream.text += stream.fragments.splice(0,count).join('');
      stream.lastPaint = now;
      this.received({streamText:stream.text, streamStatus:''});
      if (stream.fragments.length || stream.finish) stream.timer = setTimeout(paint,interval);
    };
    stream.onEvent = event => {
      if (!active()) return;
      if (event.type === 'status') {
        if (!stream.text) this.received({streamStatus:event.text});
        return;
      }
      if (!event.text) return;
      stream.fragments.push(event.text);
      if (stream.timer) return;
      const wait = interval - (Date.now() - stream.lastPaint);
      if (stream.text && wait > 0) stream.timer = setTimeout(paint,wait);
      else paint();
    };
    stream.drain = () => {
      if (!active() || !stream.text) return;
      const wait = interval - (Date.now() - stream.lastPaint);
      if (!stream.timer && wait <= 0) return;
      return new Promise(resolve => {
        stream.finish = resolve;
        stream.deadline = Date.now() + 10 * interval;
        if (!stream.timer) stream.timer = setTimeout(paint,wait);
      });
    };
    return stream;
  },
  resetSession() {
    this.stopStream();
    this.accountVersion = java.sessionVersion();
    this.session = blankSession();
    this.confirmKeys = Object.create(null);
    this.cardDraft = null;
    this.sending = false;
    this.saving = false;
    this.follow = true;
    this.reading = false;
    this.lastScrollTop = null;
    this.epoch = (this.epoch || 0) + 1;
  },
  onLoad(params) {
    if (params.view === 'orders') {
      this.redirectingToOrders = true;
      wx.redirectTo({ url: '/pages/orders/index' });
      return;
    }
    this.resetSession();
    const sample = params.sample === '1' && samples.available();
    const title = params.title ? safeDecode(params.title) : '';
    this.setData({
      mode: sample ? 'demo' : 'real',
      canDemo: samples.available(),
      contextTitle: title,
      contextBook: title ? '我想了解' + title + '的预订信息' : '',
      turns: [],
      draft: '',
      error: '',
      canRetry: false,
      recoverIndex: -1,
      dropResponse: false, realStatus: '', canChat: false, canBook: false, accessError: ''
    });
    if (wx.setNavigationBarTitle) wx.setNavigationBarTitle({ title: '邻里小帮手' });
    this.handoff = params.handoff === '1';
    this.askRulesOnEntry = !sample && !this.handoff && params.topic === 'rules';
    if (this.handoff) this.applyHandoff();
  },
  onShow() {
    if (this.redirectingToOrders) return;
    this.viewEvent = this.viewEvent || 'pending';
    if (this.data.mode === 'real') return this.refreshAccess();
  },
  onHide() { this.viewEvent = null; this.accessRevision = (this.accessRevision || 0) + 1; },
  onUnload() { this.viewEvent = null; this.epoch += 1; this.stopStream(); },
  clearThread() {
    this.resetSession();
    this.setData({ streamText:'', streamStatus:'', turns: [], draft: '', canSend: false, preferenceEditor: null, anchor: '',
      booking: null, unseen: false, saving: false, sending: false, keyboard: 0, error: '', canRetry: false,
      recoverIndex: -1, contextTitle: '', contextBook: '' });
  },
  clearPrivateTurns(realStatus) {
    this.clearThread();
    this.setData({ realStatus: realStatus || 'error', canChat: false, canBook: false,
      accessError: realStatus ? '' : '登录状态已变化，请刷新服务状态。' });
  },
  async refreshReceipts(epoch, revision) {
    // One list request per return, even when several messages reference the same order.
    const pending = new Set();
    for (const turn of this.data.turns) {
      if (activeReceipt(turn.order)) pending.add(turn.order.orderId);
      for (const order of turn.orders || []) if (activeReceipt(order)) pending.add(order.orderId);
    }
    if (!pending.size) return;
    const current = () => this.epoch === epoch && this.accessRevision === revision;
    let rows = [];
    try {
      rows = (await java.listOrders()).items;
    } catch (err) {
      if (!current()) return;
      if (err.status === 403) return this.clearPrivateTurns('restricted');
      if (err.status === 401 || err.code === 'SESSION') throw err;
      // Keep old receipts readable offline with an explicit historical label.
    }
    if (!current()) return;
    if (this.accountVersion !== java.sessionVersion()) return this.clearPrivateTurns('');
    const latest = new Map(rows.map(row => [row.orderId, row]));
    const refresh = order => {
      if (!activeReceipt(order) || !pending.has(order.orderId)) return order;
      const row = latest.get(order.orderId);
      return row ? viewOrder(row) : { ...order, stale: true, statusLabel: '上次查询时已提交' };
    };
    const turns = this.data.turns.map(turn => {
      const next = { ...turn };
      if (activeReceipt(turn.order)) {
        next.order = refresh(turn.order);
        next.text = receiptText(next.order);
      }
      if (turn.orders?.length) next.orders = turn.orders.map(refresh);
      return next;
    });
    this.setData({ turns });
  },
  async refreshAccess() {
    if (this.accountVersion !== java.sessionVersion()) this.clearPrivateTurns('loading');
    const epoch = this.epoch;
    const revision = this.accessRevision = (this.accessRevision || 0) + 1;
    this.setData({ realStatus: 'loading', canChat: false, canBook: false, accessError: '' });
    try {
      const me = await java.getMe();
      if (this.epoch !== epoch || this.accessRevision !== revision) return;
      const actions = me.allowedActions || [];
      if (me.status !== 'approved') {
        this.clearPrivateTurns('restricted');
        return;
      }
      const canChat = actions.includes('chat.send');
      const canBook = actions.includes('drafts.create');
      this.setData({ realStatus: 'approved', canChat, canBook, booking: canChat && canBook ? this.data.booking : null });
      if (this.viewEvent === 'pending' && canChat && !this.handoff) {
        this.viewEvent = 'recorded';
        events.track('agent_open');
      }
      await this.refreshReceipts(epoch, revision);
      if (this.epoch !== epoch || this.accessRevision !== revision) return;
      if (canChat && this.askRulesOnEntry) {
        this.askRulesOnEntry = false;
        await this.send('社区规则');
      }
    } catch (err) {
      if (this.epoch !== epoch || this.accessRevision !== revision) return;
      if (err.status === 401 || err.code === 'SESSION' || err.status === 403) this.clearPrivateTurns('error');
      this.setData({ realStatus: 'error', accessError: err.message || '住户资格查询失败，请重试。' });
    }
  },
  applyHandoff() {
    const card = consume();
    if (!card || !card.draft) return;
    const demo = card.mode !== 'real';
    if (demo && !samples.available()) return;
    const reply = present({
      conversationId: uuid(),
      messageId: uuid(),
      kind: 'draft',
      text: card.text || (demo ? '这是演示草稿，还没有扣库存。' : '请核对这份手动草稿。草稿还没有扣库存，只有点确认才会提交。'),
      citations: [],
      draft: card.draft
    }, { demo });
    if (demo) this.session.conversationId = reply.conversationId;
    this.setData({ mode: demo ? 'demo' : 'real', turns: [reply], anchor: 'tail-a' });
  },
  switchMode(e) {
    const mode = e.currentTarget.dataset.mode;
    if ((mode !== 'demo' && mode !== 'real') || mode === this.data.mode) return;
    if (!this.data.canDemo || this.saving) return;
    this.clearThread();
    this.setData({ mode, toolsOpen: false, dropResponse: false, realStatus: '', canChat: false, canBook: false, accessError: '' });
    if (mode === 'real') return this.refreshAccess();
  },
  onReady() { this.measureThread(); },
  measureThread() {
    if (wx.createSelectorQuery) wx.createSelectorQuery().in(this).select('.chat-main').boundingClientRect(rect => {
      if (rect) this.threadHeight = rect.height;
    }).exec();
  },
  keyboardChange(e) {
    const keyboard = Math.max(0, Number(e.detail.height) || 0);
    this.setData({ keyboard }, () => {
      this.measureThread();
      if (this.follow) this.jumpLatest();
    });
  },
  touchThread() {
    if (!this.reading) this.measureThread();
    this.reading = true;
    // The network reply can arrive between touchmove and the first scroll event.
    this.follow = false;
  },
  scrollThread(e) {
    const top = e.detail.scrollTop;
    if (this.lastScrollTop !== null && top < this.lastScrollTop) this.reading = true;
    this.lastScrollTop = top;
    if (!this.reading || !this.threadHeight) return;
    this.follow = e.detail.scrollHeight - top - this.threadHeight < 64;
    if (this.follow && this.data.unseen) this.setData({ unseen: false });
  },
  jumpLatest() {
    this.follow = true;
    this.reading = false;
    this.setData({ unseen: false, anchor: this.data.anchor === 'tail-a' ? 'tail-b' : 'tail-a' });
  },
  received(patch) {
    this.setData(patch);
    if (this.follow) this.jumpLatest();
    else this.setData({ unseen: true });
  },
  edit(e) { this.setData({ draft: e.detail.value, canSend: !!e.detail.value.trim() }); },
  toggleTools() { this.setData({ toolsOpen: !this.data.toolsOpen }); },
  toggleDrop() { if (this.data.canDemo) this.setData({ dropResponse: !this.data.dropResponse }); },
  startBooking(e) {
    const { index, id } = e.currentTarget.dataset;
    const turn = this.data.turns[index];
    if (this.data.mode === 'real' && !(this.data.canBook && this.data.canChat)) return;
    // 旧菜单保留供回看，仅允许从最近一轮报价开始选餐。
    if (Number(index) !== this.data.turns.length - 1) return;
    const offer = turn && turn.offers && turn.offers.find(row => row.offerId === id);
    if (!offer || !offer.slots.length || offer.remainingQty < 1 || this.sending || this.saving) return;
    this.setData({ booking: { index: Number(index), id, title: offer.title, serviceDate: offer.serviceDate, slots: offer.slots,
      unitPriceFen:offer.unitPriceFen, totalLabel:yuan(offer.unitPriceFen),
      slot: offer.slots.length === 1 ? offer.slots[0] : '', qty: 1, max: Math.min(5, offer.remainingQty) } });
  },
  chooseSlot(e) {
    const booking = this.data.booking;
    const slot = e.currentTarget.dataset.slot;
    if (!this.saving && booking && booking.slots.includes(slot)) this.setData({ booking: { ...booking, slot } });
  },
  stepQty(e) {
    const booking = this.data.booking;
    const delta = Number(e.currentTarget.dataset.delta);
    if (this.saving || !booking || Math.abs(delta) !== 1) return;
    const qty = Math.max(1, Math.min(booking.max, booking.qty + delta));
    this.setData({booking:{...booking, qty, totalLabel:yuan(booking.unitPriceFen * qty)}});
  },
  closeBooking() { if (!this.saving) this.setData({ booking: null }); },
  async requestDraft() {
    const booking = this.data.booking;
    if (!booking || !booking.slot || this.sending || this.saving) return;
    const choice = booking.title + '，' + (booking.slot === 'lunch' ? '午餐' : '晚餐') + booking.qty + '份';
    if (this.data.mode === 'demo') {
      this.closeBooking();
      return this.send(choice);
    }
    if (!(this.data.canBook && this.data.canChat)) return;
    const body = { offerId: booking.id, slot: booking.slot, qty: booking.qty };
    const payload = JSON.stringify(body);
    if (!this.cardDraft || this.cardDraft.payload !== payload) this.cardDraft = { payload, key: uuid() };
    const epoch = this.epoch;
    this.saving = true;
    this.setData({ saving: true, error: '' });
    try {
      const draft = await java.createDraft(body, this.cardDraft.key);
      if (this.epoch !== epoch) return;
      this.cardDraft = null;
      const messageId = uuid();
      const card = present({ messageId, conversationId: this.session.conversationId, kind: 'draft',
        text: '请核对下方的日期、餐别和金额，点击确认后才会下单。', draft });
      const selected = userTurn([booking.serviceDate, choice].filter(Boolean).join(' · '), messageId);
      this.received({ booking: null, turns: this.data.turns.concat(selected, card) });
    } catch (err) {
      if (this.epoch !== epoch) return;
      this.setData({ error: err.message || '草稿生成失败，请重试。' });
      if (err.code === 'FEATURE_DISABLED') await this.refreshAccess();
    } finally {
      if (this.epoch === epoch) { this.saving = false; this.setData({ saving: false }); }
    }
  },
  fallbackAction(e) {
    const { action, text } = e.currentTarget.dataset;
    if (action === 'my_orders') return this.quickOrders();
    if (action === 'offers' && this.data.mode === 'real') return this.openResident();
    if (action === 'contact_admin') return wx.showModal({ title: '联系管理员', content: '请在本小区微信群联系群管理员。', showCancel: false });
    return this.send(text);
  },
  canManageChat() {
    if (this.data.mode !== 'real' || !this.data.canChat || this.sending || this.saving) return false;
    if (this.accountVersion === java.sessionVersion()) return true;
    this.clearPrivateTurns('');
    return false;
  },
  confirmChatAction(title, content, confirmText, action) {
    const epoch = this.epoch, revision = this.accessRevision, last = this.data.turns.length;
    wx.showModal({ title, content, confirmText, success: result => {
      if (result.confirm && this.epoch === epoch && this.accessRevision === revision &&
          this.data.turns.length === last && this.canManageChat()) return action();
    } });
  },
  newConversation() {
    if (!this.canManageChat() || !this.data.turns.length) return;
    if (this.data.turns.some(turn => turn.recovery)) {
      wx.showToast?.({ title: '请先查订单确认结果', icon: 'none' });
      return;
    }
    this.confirmChatAction('开始新对话？', '本页的消息和草稿将清除。已提交的订单和已保存的偏好会保留。',
      '新对话', () => this.clearThread());
  },
  openPreferences() {
    if (!this.canManageChat()) return;
    if (this.data.preferenceEditor) return this.jumpLatest();
    return this.send('我的偏好');
  },
  togglePreference(e) {
    const editor = this.data.preferenceEditor;
    if (!editor || !this.canManageChat()) return;
    const options = editor.options.map(option => option.label === e.currentTarget.dataset.label
      ? { ...option, selected: !option.selected } : option);
    const selection = options.filter(option => option.selected).map(option => option.label).join('、');
    this.setData({ preferenceEditor: { ...editor, options, selection } });
  },
  savePreferences() {
    const editor = this.data.preferenceEditor;
    if (!editor || !this.canManageChat() || !editor.selection || editor.selection === editor.original) return;
    return this.send('将我的偏好改为' + editor.selection);
  },
  clearPreferences() {
    if (!this.data.preferenceEditor?.original || !this.canManageChat()) return;
    this.confirmChatAction('清空饮食偏好？', '本小区后续的餐食推荐将不再参考已保存的口味。', '清空',
      () => this.send('清空我的偏好'));
  },
  async send(e) {
    const preset = typeof e === 'string' ? e : e && e.currentTarget && e.currentTarget.dataset.text;
    const value = !preset && e && e.type === 'confirm' ? e.detail.value : this.data.draft;
    const text = String(preset || value || '').trim();
    if (!text) {
      if (wx.showToast) wx.showToast({ title: '请填写消息', icon: 'none' });
      return;
    }
    if (this.sending || this.saving || (this.data.mode === 'real' && !this.canManageChat())) return;
    this.sending = true;
    const epoch = this.epoch;
    const mode = this.data.mode;
    const body = outgoing(this.session, text);
    const turns = this.data.turns.slice();
    if (!turns.some(turn => turn.role === 'user' && turn.messageId === body.messageId))
      turns.push(userTurn(body.text, body.messageId));
    this.cardDraft = null;
    this.setData({ turns, streamText:'', streamStatus:'', booking: null, preferenceEditor: null, ...(preset ? {} : { draft: '', canSend: false }), sending: true, error: '', canRetry: false, recoverIndex: -1 });
    this.jumpLatest();
    try {
      const reply = mode === 'demo'
        ? demoReply(this.session, body.text, Date.now(), this.data.contextTitle)
        : await java.sendMessage(body, this.beginStream());
      if (this.epoch !== epoch) return;
      if (this.stream) await this.stream.drain();
      if (this.epoch !== epoch) return;
      if (mode === 'real' && this.accountVersion !== java.sessionVersion()) return this.clearPrivateTurns('');
      const view = present(reply, { demo: mode === 'demo', question: body.text });
      remember(this.session, reply);
      const next = this.data.turns.slice();
      const dismissed = reply.dismissedDraftId;
      if (mode === 'real' && reply.kind === 'text' && reply.messageId === body.messageId &&
          typeof dismissed === 'string' && /^[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}$/i.test(dismissed) &&
          !this.confirmKeys[dismissed]) {
        next.forEach((turn, index) => {
          if (turn.role === 'assistant' && turn.draft?.source === 'agent' && turn.draft.draftId === dismissed &&
              turn.conversationId === view.conversationId) dropDraft(next, index);
        });
      }
      const existing = next.findIndex(turn => turn.role === 'assistant' && turn.messageId === view.messageId);
      if (existing >= 0) next[existing] = view;
      else next.push(view);
      this.received({ turns: next, streamText:'', streamStatus:'', sending:false,
        preferenceEditor: mode === 'real' ? preferenceEditor(body.text, reply) : null });
    } catch (err) {
      if (this.epoch !== epoch) return;
      if (mode === 'real' && (this.accountVersion !== java.sessionVersion() || err?.code === 'SESSION' || err?.status === 401))
        return this.clearPrivateTurns('');
      if (err?.code === 'MEMBER_REVOKED' || err?.code === 'MEMBER_PENDING' ||
          (err?.status === 403 && err.code !== 'FEATURE_DISABLED')) return this.clearPrivateTurns('restricted');
      // Restore a failed typed question without overwriting anything composed while waiting.
      const restored = !preset && !this.data.draft ? { draft: body.text, canSend: true } : {};
      this.setData({ ...restored, streamText:'', streamStatus:'', sending:false, error: (err && err.message) || '真实服务连不上，请重试', canRetry: true });
      if (err && err.code === 'FEATURE_DISABLED') await this.refreshAccess();
    } finally {
      if (this.epoch === epoch) {
        this.stopStream();
        this.sending = false;
        if (this.data.sending) this.setData({ sending:false, streamStatus:'', streamText:'' });
      }
    }
  },
  retry() {
    const pending = this.session && this.session.pending;
    if (!pending) return;
    return this.data.draft.trim() === pending.text ? this.send() : this.send(pending.text);
  },
  openResident() {
    wx.navigateTo({ url: '/pages/resident/index' });
  },
  quickOrders() {
    if (this.data.mode === 'demo') return this.send('我的订单');
    if (this.data.realStatus === 'approved') wx.navigateTo({ url: '/pages/orders/index' });
  },
  async openPostReference(e) {
    const { index, ref } = e.currentTarget.dataset;
    const turn = this.data.turns[index];
    const source = turn && turn.postReferences && turn.postReferences[ref];
    if (!source || source.loading || source.unavailable || this.data.mode !== 'real' || this.data.realStatus !== 'approved') return;
    const epoch = this.epoch, revision = this.accessRevision;
    const update = patch => {
      const turns = this.data.turns.slice();
      const current = turns[index];
      if (this.epoch !== epoch || !current || current.id !== turn.id) return;
      const refs = current.postReferences.slice();
      refs[ref] = { ...refs[ref], ...patch };
      // The reply text may also quote this post. Discard the stale text together with its excerpt.
      turns[index] = { ...current, postReferences: refs,
        ...(patch.unavailable ? {text: refs.every(item => item.unavailable) ? '引用的原帖已不可见。' : '部分原帖已不可见，其余引用见下方。'} : {}) };
      this.setData({ turns });
    };
    update({ loading: true, problem: '' });
    try {
      const post = await require('../../resident-board').getPost(source.postId);
      if (!post || post.postId !== source.postId) throw Object.assign(new Error('原帖不可用'), {status:404});
      update({ loading: false });
      if (this.epoch !== epoch || this.accessRevision !== revision || this.data.realStatus !== 'approved') return;
      wx.navigateTo({url: '/pages/detail/index?id=' + encodeURIComponent(source.postId),
        fail: () => update({ problem: '详情页暂时打不开，请重试。' })});
    } catch (err) {
      if (this.epoch !== epoch) return;
      const unavailable = [401,403,404,410].includes(err.status);
      update(unavailable ? { loading: false, unavailable: true, title: '', quote: '', published: '', problem: '原帖已下架或当前不可见。' }
        : { loading: false, problem: '暂时读不到原帖，请重试。' });
      if ((err.status === 401 || err.status === 403) && this.accessRevision === revision) await this.refreshAccess();
    }
  },
  async openCitation(e) {
    const index = Number(e.currentTarget.dataset.index);
    if (this.data.mode === 'real' && this.data.realStatus !== 'approved') return;
    const citeIndex = Number(e.currentTarget.dataset.cite);
    const turns = this.data.turns.slice();
    const turn = turns[index];
    if (!turn || !turn.citations || !turn.citations[citeIndex]) return;
    const item = turn.citations[citeIndex];
    if (item.loading) return;
    const update = patch => {
      const rows = this.data.turns.slice();
      const current = rows[index];
      if (!current || current.id !== turn.id) return;
      const citations = current.citations.slice();
      citations[citeIndex] = { ...citations[citeIndex], ...patch };
      rows[index] = { ...current, citations };
      this.setData({ turns: rows });
    };
    if (item.opened) return update({ opened: false });
    if (this.data.mode === 'demo') return update({ opened: true, body: item.quote, note: '演示原文' });
    const epoch = this.epoch;
    update({ loading: true, problem: '' });
    try {
      const doc = await java.knowledge(item.docId, item.version);
      if (this.epoch !== epoch) return;
      const sameVersion = doc.docId === item.docId && doc.version === item.version;
      const section = sameVersion && (doc.sections || []).find(row => row.section === item.section);
      update({ opened: true, loading: false, missing: !section, body: section ? section.text : '原文中未找到该段落。', note: doc.title });
    } catch (err) {
      if (this.epoch !== epoch) return;
      const missing = err.status === 404;
      update({ opened: missing, loading: false, missing, body: missing ? '这条引用已撤回或当前不可见。' : '',
        problem: missing ? '' : '暂时无法读取，点此重试' });
    }
  },
  dropDraft(e) {
    if (this.sending || this.saving) return;
    const index = Number(e.currentTarget.dataset.index);
    const turns = this.data.turns.slice();
    if (dropDraft(turns, index)) this.setData({ turns });
  },
  async submitOrder(e) {
    const index = Number(e.currentTarget.dataset.index);
    const turns = this.data.turns.slice();
    const turn = turns[index];
    if (!turn || !turn.draft || turn.order || this.sending || this.saving) return;
    if (this.data.mode === 'demo') {
      const order = viewOrder(demoOrder(turn.draft));
      this.session.orders.push(order);
      this.attachOrder(index, order);
      return;
    }
    const draftId = turn.draft.draftId;
    const epoch = this.epoch;
    this.saving = true;
    this.setData({ saving: true, error: '' });
    try {
      if (!this.data.realStatus) await this.refreshAccess();
      if (this.epoch !== epoch || this.accountVersion !== java.sessionVersion() || this.data.realStatus !== 'approved' ||
          this.data.turns[index]?.draft?.draftId !== draftId || (!this.data.canBook && !this.confirmKeys[draftId])) return;
      if (!this.confirmKeys[draftId]) this.confirmKeys[draftId] = uuid();
      const key = this.confirmKeys[draftId];
      const order = await java.confirmDraft(draftId, key);
      if (this.epoch !== epoch) return;
      if (this.data.dropResponse) throw Object.assign(new Error('未收到确认结果。可以重试确认，或按草稿回查。同一笔订单不会重复创建。'), { code: 'DROPPED' });
      this.attachOrder(index, order);
    } catch (err) {
      if (this.epoch !== epoch) return;
      this.orderProblem(index, (err && err.message) || '确认失败，请重试');
      if (err && err.code === 'FEATURE_DISABLED') await this.refreshAccess();
    } finally {
      if (this.epoch === epoch) { this.saving = false; this.setData({ saving: false }); }
    }
  },
  async lookupOrder(e) {
    const index = Number(e.currentTarget.dataset.index);
    const turn = this.data.turns[index];
    if (this.sending || this.saving || !turn || !turn.draft) return;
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
      const match = items.find(row => row.draftId === draftId);
      if (!match) {
        this.orderProblem(index, '还没有查到这笔订单。可使用原确认键重试。');
        return;
      }
      this.attachOrder(index, match);
    } catch (err) {
      if (this.epoch !== epoch) return;
      this.orderProblem(index, (err && err.message) || '回查失败，请重试');
    } finally {
      if (this.epoch === epoch) { this.saving = false; this.setData({ saving: false }); }
    }
  },
  orderProblem(index, message) {
    const turns = this.data.turns.slice();
    turns[index] = { ...turns[index], recovery: message };
    this.setData({ turns, error: message, recoverIndex: index });
  },
  attachOrder(index, order) {
    const turns = this.data.turns.slice();
    const turn = turns[index];
    if (!turn) return;
    const receipt = viewOrder(order);
    turns[index] = { ...turn, recovery: '', order: receipt, draft: null,
      text: receiptText(receipt) };
    this.setData({ turns, error: '', recoverIndex: -1 });
  }
});

function safeDecode(value) {
  try { return decodeURIComponent(value); }
  catch (e) { return value; }
}
