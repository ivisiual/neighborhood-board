const samples = require('../../samples');
const java = require('../../java-client');
const events = require('../../client-events');
const {
  yuan, blankSession, outgoing, remember, demoReply, present, demoOrder, viewOrder, consume, uuid, preferenceEditor
} = require('../../chat-model');

function userTurn(text, messageId) {
  return { id: 'u-' + messageId, role: 'user', text, messageId };
}

// Java 按住户限流。只在本次登录内共享到期时间，不共享消息和输入内容。
let chatLimit;

function waitMillis() {
  if (!chatLimit) return 0;
  const left = chatLimit.until - Date.now();
  if (chatLimit.owner === java.sessionVersion() && left > 0) return left;
  chatLimit = null;
  return 0;
}

function activeReceipt(order) {
  return order && !order.demo && order.status === 'SUBMITTED';
}

// 服务端检查过已存在的订单后，才会明确返回下列业务拒绝。
const declined = new Map([
  ['DRAFT_EXPIRED', '草稿已过期'],
  ['CUTOFF_REACHED', '餐食已截单'],
  ['OUT_OF_STOCK', '剩余份数不足'],
  ['TERMS_CHANGED', '餐食报价已变化']
]);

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
    streamText: '', streamStatus: '', sending: false, saving: false, error: '', messageError: '', canRetry: false, retryMessageId: '', recoverIndex: -1,
    dropResponse: false, anchor: '', toolsOpen: false, booking: null, unseen: false, keyboard: 0, canSend: false,
    realStatus: '', canChat: false, canBook: false, accessError: '', preferenceEditor: null, retrySeconds: 0
  },
  refreshWait() {
    clearTimeout(this.waitTimer);
    const left = this.data.mode === 'real' ? waitMillis() : 0;
    const retrySeconds = Math.ceil(left / 1000);
    if (this.data.retrySeconds !== retrySeconds) this.setData({ retrySeconds });
    if (left && !this.hidden) {
      const epoch = this.epoch;
      this.waitTimer = setTimeout(() => {
        if (!this.hidden && this.currentAccount(epoch)) this.refreshWait();
      }, left % 1000 || 1000);
    }
    return left > 0;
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
  beginStream(restoreInput) {
    const stream = {fragments:[], text:'', timer:null, lastPaint:0, restoreInput};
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
    this.restoredMessageId = '';
    this.confirmKeys = Object.create(null);
    this.confirmingAction = null;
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
      error: '', messageError: '',
      canRetry: false, retryMessageId: '',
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
    this.hidden = false;
    this.refreshWait();
    this.viewEvent = this.viewEvent || 'pending';
    if (this.data.mode === 'real') return this.refreshAccess();
  },
  onHide() {
    this.hidden = true;
    clearTimeout(this.waitTimer);
    this.confirmingAction = null;
    this.viewEvent = null;
    this.accessRevision = (this.accessRevision || 0) + 1;
    if (this.data.keyboard) this.setData({keyboard:0});
    // 已收齐的回复直接结束逐帧绘制。其余请求保留原消息号，由住户决定是否重试。
    const stream = this.stream;
    if (!stream) return;
    if (stream.finish) return stream.finish();
    this.stopStream();
    this.sending = false;
    if (this.currentAccount(this.epoch)) this.messageProblem('回复已中断，重试可继续查看结果。', stream.restoreInput);
  },
  onUnload() {
    this.hidden = true;
    clearTimeout(this.waitTimer);
    this.viewEvent = null;
    this.epoch += 1;
    this.stopStream();
  },
  clearThread() {
    this.resetSession();
    this.setData({ streamText:'', streamStatus:'', turns: [], draft: '', canSend: false, preferenceEditor: null, anchor: '',
      booking: null, unseen: false, saving: false, sending: false, keyboard: 0, error: '', messageError: '', canRetry: false, retryMessageId: '',
      recoverIndex: -1, contextTitle: '', contextBook: '' });
    this.refreshWait();
  },
  clearPrivateTurns(realStatus) {
    this.clearThread();
    this.setData({ realStatus: realStatus || 'error', canChat: false, canBook: false,
      accessError: realStatus ? '' : '登录状态已变化，请刷新服务状态。' });
  },
  // 旧会话的请求只能结束自身，不能清除新会话；同一页面换号时立即撤下私有内容。
  currentAccount(epoch, error) {
    if (this.epoch !== epoch) return false;
    if (this.data.mode === 'demo') return true;
    if (this.accountVersion !== java.sessionVersion() || error?.code === 'SESSION' || error?.status === 401) {
      this.clearPrivateTurns('');
      return false;
    }
    if (error?.code === 'MEMBER_REVOKED' || error?.code === 'MEMBER_PENDING' ||
        (error?.status === 403 && error.code !== 'FEATURE_DISABLED')) {
      this.clearPrivateTurns('restricted');
      return false;
    }
    return true;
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
      if (this.accessRevision !== revision || !this.currentAccount(epoch)) return;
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
    if (!this.data.canDemo || this.saving || this.sending) return;
    if (this.data.turns.some(turn => turn.recovery)) {
      wx.showToast?.({ title: '请先查订单确认结果', icon: 'none' });
      return;
    }
    this.clearThread();
    this.setData({ mode, toolsOpen: false, dropResponse: false, realStatus: '', canChat: false, canBook: false, accessError: '' });
    this.refreshWait();
    if (mode === 'real') return this.refreshAccess();
  },
  onReady() { this.measureThread(); },
  measureThread() {
    if (wx.createSelectorQuery) wx.createSelectorQuery().in(this).select('.chat-main').boundingClientRect(rect => {
      if (rect) this.threadHeight = rect.height;
    }).exec();
  },
  keyboardChange(e) {
    if (this.hidden) return;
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
  edit(e) {
    if (this.hidden || !this.currentAccount(this.epoch)) return;
    // 手动输入（包括删空）优先于失败回填，即使文字碰巧与上一个问题相同。
    this.restoredMessageId = '';
    if (this.stream) this.stream.restoreInput = false;
    this.confirmingAction = null;
    this.setData({ draft: e.detail.value, canSend: !!e.detail.value.trim() });
  },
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
    if (!booking || !booking.slot || this.hidden || this.sending || this.saving || !this.currentAccount(this.epoch)) return;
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
      if (!this.currentAccount(epoch)) return;
      this.cardDraft = null;
      const messageId = uuid();
      const card = present({ messageId, conversationId: this.session.conversationId, kind: 'draft',
        text: '请核对下方的日期、餐别和金额，点击确认后才会下单。', draft });
      const selected = userTurn([booking.serviceDate, choice].filter(Boolean).join(' · '), messageId);
      this.received({ booking: null, turns: this.data.turns.concat(selected, card) });
    } catch (err) {
      if (!this.currentAccount(epoch, err)) return;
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
    return this.data.mode === 'real' && this.data.canChat && !this.hidden && !this.sending &&
      !this.saving && this.currentAccount(this.epoch);
  },
  confirmChatAction(title, content, confirmText, action) {
    if (this.confirmingAction) return;
    const epoch = this.epoch, revision = this.accessRevision, last = this.data.turns.length;
    const token = this.confirmingAction = {};
    const release = () => {
      if (this.confirmingAction === token) this.confirmingAction = null;
    };
    wx.showModal({ title, content, confirmText, fail: release, success: result => {
      if (this.confirmingAction !== token) return;
      release();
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
    this.confirmingAction = null;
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
  messageProblem(message, restoreInput) {
    const pending = this.session.pending;
    if (!pending) return;
    this.restoredMessageId = restoreInput && !this.data.draft ? pending.messageId : '';
    const restored = this.restoredMessageId ? { draft: pending.text, canSend: true } : {};
    this.setData({ ...restored, streamText:'', streamStatus:'', sending:false, error:message,
      messageError:message, canRetry:true, retryMessageId:pending.messageId });
  },
  async send(e) {
    const preset = typeof e === 'string' ? e : e && e.currentTarget && e.currentTarget.dataset.text;
    const confirm = e?.type === 'confirm' && typeof e.detail?.value === 'string';
    const value = confirm ? e.detail.value : this.data.draft;
    const text = String(preset || value || '').trim();
    if (this.hidden) return;
    if (this.sending || this.saving || this.refreshWait()) {
      // 键盘确认事件可能先于最后一次 input，不自动发送第二条，也不把重复确认填回去。
      if (confirm && text && text !== this.session.pending?.text) this.edit(e);
      return;
    }
    if (this.data.mode === 'real' && !this.canManageChat()) return;
    if (!text) {
      if (wx.showToast) wx.showToast({ title: '请填写消息', icon: 'none' });
      return;
    }
    this.sending = true;
    this.confirmingAction = null;
    const epoch = this.epoch;
    const mode = this.data.mode;
    const previous = this.session.pending;
    const autoFilled = previous?.messageId === this.restoredMessageId;
    this.restoredMessageId = '';
    const body = outgoing(this.session, text);
    const turns = this.data.turns.slice();
    const sameQuestion = previous?.messageId === body.messageId;
    if (previous && !sameQuestion) {
      const index = turns.findIndex(turn => turn.role === 'user' && turn.messageId === previous.messageId);
      if (index >= 0) turns[index] = { ...turns[index], unanswered:true };
    }
    if (!turns.some(turn => turn.role === 'user' && turn.messageId === body.messageId))
      turns.push(userTurn(body.text, body.messageId));
    this.cardDraft = null;
    this.setData({ turns, streamText:'', streamStatus:'', booking: null, preferenceEditor: null,
      ...(!preset || autoFilled ? { draft: '', canSend: false } : {}), sending:true, error:'', messageError:'',
      canRetry:false, retryMessageId:'', recoverIndex:-1 });
    this.jumpLatest();
    const stream = mode === 'real' ? this.beginStream(!preset || (autoFilled && sameQuestion)) : null;
    try {
      const reply = mode === 'demo'
        ? demoReply(this.session, body.text, Date.now(), this.data.contextTitle)
        : await java.sendMessage(body, stream);
      if (stream?.cancelled || !this.currentAccount(epoch)) return;
      if (reply?.messageId !== body.messageId || typeof reply.text !== 'string' || !reply.kind ||
          (body.conversationId && reply.conversationId && reply.conversationId !== body.conversationId))
        throw Error('回复与本次提问不匹配，请重试。');
      if (stream) await stream.drain();
      if (stream?.cancelled || !this.currentAccount(epoch)) return;
      const view = present(reply, { demo: mode === 'demo', question: body.text });
      remember(this.session, reply);
      const next = this.data.turns.slice();
      const dismissed = reply.dismissedDraftId;
      if (mode === 'real' && ['text', 'offers', 'orders'].includes(reply.kind) &&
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
      if (stream?.cancelled || !this.currentAccount(epoch, err)) return;
      if (err?.status === 429) {
        const seconds = Number(err.retryAfter);
        const until = Date.now() + seconds * 1000;
        if (/^\d+$/.test(err.retryAfter) && seconds > 0 && Number.isSafeInteger(until)) {
          chatLimit = { owner: this.accountVersion, until };
          this.refreshWait();
          return this.messageProblem('可以重试上一条消息，也可以继续提问。', stream?.restoreInput);
        }
        return this.messageProblem('请求过于频繁，请稍后再试。', stream?.restoreInput);
      }
      this.messageProblem(err?.message || '真实服务连不上，请重试', stream?.restoreInput);
      if (err && err.code === 'FEATURE_DISABLED') await this.refreshAccess();
    } finally {
      if (this.epoch === epoch && !stream?.cancelled) {
        this.stopStream();
        this.sending = false;
        if (this.data.sending) this.setData({ sending:false, streamStatus:'', streamText:'' });
      }
    }
  },
  retry(e) {
    const pending = this.session?.pending;
    if (!this.data.canRetry || !pending || (e && e.currentTarget?.dataset?.messageId !== pending.messageId)) return;
    return this.send(pending.text);
  },
  openResident() {
    wx.navigateTo({ url: '/pages/resident/index' });
  },
  quickOrders() {
    if (this.data.mode === 'demo') return this.send('我的订单');
    if (this.data.realStatus === 'approved') wx.navigateTo({ url: '/pages/orders/index' });
  },
  async openPostReference(e) {
    if (this.hidden || !this.currentAccount(this.epoch)) return;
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
      if (!this.currentAccount(epoch)) return;
      if (!post || post.postId !== source.postId) throw Object.assign(new Error('原帖不可用'), {status:404});
      update({ loading: false });
      if (this.epoch !== epoch || this.accessRevision !== revision || this.data.realStatus !== 'approved') return;
      wx.navigateTo({url: '/pages/detail/index?id=' + encodeURIComponent(source.postId),
        fail: () => update({ problem: '详情页暂时打不开，请重试。' })});
    } catch (err) {
      if (!this.currentAccount(epoch,err.status === 403 ? null : err)) return;
      const unavailable = [401,403,404,410].includes(err.status);
      update(unavailable ? { loading: false, unavailable: true, title: '', quote: '', published: '', problem: '原帖已下架或当前不可见。' }
        : { loading: false, problem: '暂时读不到原帖，请重试。' });
      if ((err.status === 401 || err.status === 403) && this.accessRevision === revision) await this.refreshAccess();
    }
  },
  async openCitation(e) {
    if (this.hidden || !this.currentAccount(this.epoch)) return;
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
      if (!this.currentAccount(epoch)) return;
      const sameVersion = doc.docId === item.docId && doc.version === item.version;
      const section = sameVersion && (doc.sections || []).find(row => row.section === item.section);
      update({ opened: true, loading: false, missing: !section, body: section ? section.text : '原文中未找到该段落。', note: doc.title });
    } catch (err) {
      if (!this.currentAccount(epoch,err)) return;
      const missing = err.status === 404;
      update({ opened: missing, loading: false, missing, body: missing ? '这条引用已撤回或当前不可见。' : '',
        problem: missing ? '' : '暂时无法读取，点此重试' });
    }
  },
  // 重新开聊或换账号后，同一个消息下标可能已被另一份草稿占用。
  draftFromTap(e) {
    if (this.hidden || this.sending || this.saving || !this.currentAccount(this.epoch)) return;
    const { index: raw, draftId } = e?.currentTarget?.dataset || {};
    const index = typeof raw === 'string' && /^\d+$/.test(raw) ? Number(raw) : raw;
    if (!Number.isSafeInteger(index) || index < 0 || typeof draftId !== 'string' || !draftId) return;
    const turn = this.data.turns[index];
    if (turn?.draft?.draftId !== draftId || turn.order) return;
    return { index, draftId, turn };
  },
  dropDraft(e) {
    const target = this.draftFromTap(e);
    if (!target) return;
    const turns = this.data.turns.slice();
    if (dropDraft(turns, target.index)) this.setData({ turns });
  },
  async submitOrder(e) {
    const target = this.draftFromTap(e);
    if (!target) return;
    const { index, draftId, turn } = target;
    if (this.data.mode === 'demo') {
      const order = viewOrder(demoOrder(turn.draft));
      this.session.orders.push(order);
      this.attachOrder(index, order);
      return;
    }
    const epoch = this.epoch;
    this.saving = true;
    this.setData({ saving: true, error: '' });
    try {
      if (!this.data.realStatus) await this.refreshAccess();
      if (!this.currentAccount(epoch) || this.hidden || this.data.realStatus !== 'approved' ||
          this.data.turns[index]?.draft?.draftId !== draftId || (!this.data.canBook && !this.confirmKeys[draftId])) return;
      if (!this.confirmKeys[draftId]) this.confirmKeys[draftId] = uuid();
      const key = this.confirmKeys[draftId];
      const order = await java.confirmDraft(draftId, key);
      if (!this.currentAccount(epoch) || this.data.turns[index]?.draft?.draftId !== draftId) return;
      if (this.data.dropResponse) throw Object.assign(new Error('未收到确认结果。可以重试确认，或按草稿回查。同一笔订单不会重复创建。'), { code: 'DROPPED' });
      if (!order?.orderId || order.draftId !== draftId) throw Error('确认结果与草稿不匹配，请查确认结果。');
      this.attachOrder(index, order);
    } catch (err) {
      if (!this.currentAccount(epoch,err) || this.data.turns[index]?.draft?.draftId !== draftId) return;
      const reason = declined.get(err?.code);
      if (reason) {
        const latest = this.data.turns.slice();
        latest[index] = {...latest[index], draft:null, recovery:'', text:reason + '，本次未下单。请查看最新菜单再选择。'};
        delete this.confirmKeys[draftId];
        this.setData({turns:latest, error:this.data.messageError, recoverIndex:-1});
        return;
      }
      this.orderProblem(index, (err && err.message) || '确认失败，请重试');
      if (err && err.code === 'FEATURE_DISABLED') await this.refreshAccess();
    } finally {
      if (this.epoch === epoch) { this.saving = false; this.setData({ saving: false }); }
    }
  },
  async lookupOrder(e) {
    const target = this.draftFromTap(e);
    if (!target) return;
    const { index, draftId } = target;
    if (this.data.mode === 'demo') {
      const found = this.session.orders.find(order => order.draftId === draftId);
      if (!found) {
        this.setData({ error: '还没有演示订单。请先点确认。', recoverIndex: index });
        return;
      }
      this.attachOrder(index, found);
      return;
    }
    const epoch = this.epoch;
    this.saving = true;
    this.setData({ saving: true, error: '' });
    try {
      const page = await java.listOrders(draftId);
      if (!this.currentAccount(epoch) || this.data.turns[index]?.draft?.draftId !== draftId) return;
      const items = page && page.items || [];
      const match = items.find(row => row.orderId && row.draftId === draftId);
      if (!match) {
        this.orderProblem(index, '还没有查到这笔订单。可使用原确认键重试。');
        return;
      }
      this.attachOrder(index, match);
    } catch (err) {
      if (!this.currentAccount(epoch,err) || this.data.turns[index]?.draft?.draftId !== draftId) return;
      this.orderProblem(index, (err && err.message) || '回查失败，请重试');
    } finally {
      if (this.epoch === epoch) { this.saving = false; this.setData({ saving: false }); }
    }
  },
  orderProblem(index, message) {
    this.confirmingAction = null;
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
    this.setData({ turns, error: this.data.messageError, recoverIndex: -1 });
  }
});

function safeDecode(value) {
  try { return decodeURIComponent(value); }
  catch (e) { return value; }
}
