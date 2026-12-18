// 聊天页的纯展示与演示对话。真实请求不经过这里。
const DEV_OFFER_ID = '00000000-0000-4000-8000-000000000301';

function uuid() {
  const hex = '0123456789abcdef';
  const bytes = Array.from({ length: 16 }, () => Math.floor(Math.random() * 256));
  bytes[6] = (bytes[6] & 0x0f) | 0x40;
  bytes[8] = (bytes[8] & 0x3f) | 0x80;
  const raw = bytes.map(value => hex[value >> 4] + hex[value & 15]).join('');
  return raw.slice(0, 8) + '-' + raw.slice(8, 12) + '-' + raw.slice(12, 16) + '-' + raw.slice(16, 20) + '-' + raw.slice(20);
}

function yuan(fen) {
  if (typeof fen !== 'number' || !Number.isFinite(fen)) return '';
  const negative = fen < 0;
  const absolute = Math.abs(Math.trunc(fen));
  const whole = Math.floor(absolute / 100);
  const remainder = absolute % 100;
  const body = remainder === 0 ? String(whole) : whole + '.' + String(remainder).padStart(2, '0');
  return (negative ? '-' : '') + body + ' 元';
}

function slotLabel(slot) {
  if (slot === 'lunch') return '午餐';
  if (slot === 'dinner') return '晚餐';
  return slot || '';
}

function shortWhen(value) {
  if (!value || /^\d{4}-\d{2}-\d{2}$/.test(value)) return value || '';
  const time = Date.parse(value);
  return Number.isFinite(time) ? isoShanghai(time).slice(0, 16).replace('T', ' ') : '';
}

function isoShanghai(ms) {
  return new Date(ms + 8 * 3600000).toISOString().slice(0, 19) + '+08:00';
}

function demoOffer(now = Date.now()) {
  const serviceDate = new Date(now + 32 * 3600000).toISOString().slice(0, 10);
  return {
    offerId: DEV_OFFER_ID,
    title: '番茄牛腩饭',
    unitPriceFen: 1800,
    remainingQty: 7,
    serviceDate,
    slots: ['lunch', 'dinner'],
    cutoffAt: serviceDate + 'T10:30:00+08:00',
    termsVersion: 1,
    pickupNote: '北门取餐台'
  };
}

function parseQty(text) {
  const digit = String(text).match(/(\d+)\s*份/);
  if (digit) return Number(digit[1]);
  const map = { 一: 1, 二: 2, 两: 2, 三: 3, 四: 4, 五: 5 };
  const chinese = String(text).match(/([一二两三四五])\s*份/);
  return chinese ? map[chinese[1]] : null;
}

function parseSlot(text) {
  if (/午餐|午饭|中午/.test(text)) return 'lunch';
  if (/晚餐|晚饭|晚上|今晚/.test(text)) return 'dinner';
  return '';
}

function blankSession() {
  return { conversationId: '', pending: null, replies: Object.create(null), orders: [] };
}

function outgoing(session, text) {
  const trimmed = String(text || '').trim();
  if (!trimmed) return null;
  const reuse = session.pending && session.pending.text === trimmed;
  const messageId = reuse ? session.pending.messageId : uuid();
  session.pending = { text: trimmed, messageId };
  const body = { messageId, text: trimmed };
  if (session.conversationId) body.conversationId = session.conversationId;
  return body;
}

function remember(session, reply) {
  if (reply && reply.conversationId) session.conversationId = reply.conversationId;
  if (reply && session.pending && reply.messageId === session.pending.messageId) session.pending = null;
  return reply;
}

function demoDraft(options = {}, now = Date.now()) {
  const offer = demoOffer(now);
  const qty = options.qty == null ? 2 : options.qty;
  const slot = options.slot || 'dinner';
  return {
    draftId: options.draftId || uuid(),
    offerId: offer.offerId,
    title: offer.title,
    unitPriceFen: offer.unitPriceFen,
    serviceDate: offer.serviceDate,
    cutoffAt: offer.cutoffAt,
    termsVersion: offer.termsVersion,
    pickupNote: offer.pickupNote,
    slot,
    qty,
    totalFen: offer.unitPriceFen * qty,
    expiresAt: options.expiresAt || isoShanghai(now + 10 * 60 * 1000),
    source: options.source || 'agent'
  };
}

function demoOrder(draft, now = Date.now()) {
  return {
    draftId: draft.draftId,
    offerId: draft.offerId,
    title: draft.title,
    unitPriceFen: draft.unitPriceFen,
    serviceDate: draft.serviceDate,
    slot: draft.slot,
    qty: draft.qty,
    totalFen: draft.totalFen,
    cutoffAt: draft.cutoffAt,
    termsVersion: draft.termsVersion,
    source: draft.source,
    pickupNote: draft.pickupNote,
    orderId: uuid(),
    status: 'SUBMITTED',
    createdAt: isoShanghai(now),
    version: 1,
    demo: true
  };
}

function viewOffer(offer) {
  const slots = offer.slots || [];
  return {
    ...offer,
    unitLabel: yuan(offer.unitPriceFen),
    slotText: slots.map(slotLabel).join('、'),
    remainText: '余 ' + offer.remainingQty + ' 份',
    cutoffLabel: shortWhen(offer.cutoffAt),
    choices: slots.map(slot => ({ slot, label: slotLabel(slot) }))
  };
}

function viewDraft(draft) {
  return {
    ...draft,
    unitLabel: yuan(draft.unitPriceFen),
    totalLabel: yuan(draft.totalFen),
    slotLabel: slotLabel(draft.slot),
    priceLine: yuan(draft.unitPriceFen) + ' × ' + draft.qty,
    totalLine: '合计 ' + yuan(draft.totalFen),
    whenLabel: shortWhen(draft.serviceDate),
    cutoffLabel: shortWhen(draft.cutoffAt),
    expiresLabel: shortWhen(draft.expiresAt),
    sourceLabel: draft.source === 'manual' ? '手动预订' : '客服草稿',
    stockNote: '草稿未扣库存'
  };
}

function statusLabel(status) {
  if (status === 'SUBMITTED') return '已提交';
  if (status === 'CANCELLED') return '已取消';
  if (status === 'COMPLETED') return '已完成';
  return status || '';
}

function viewOrder(order) {
  return {
    ...order,
    unitLabel: yuan(order.unitPriceFen),
    totalLabel: yuan(order.totalFen),
    slotLabel: slotLabel(order.slot),
    priceLine: yuan(order.unitPriceFen) + ' × ' + order.qty,
    totalLine: '合计 ' + yuan(order.totalFen),
    statusLabel: statusLabel(order.status),
    demoNote: order.demo ? '这是演示订单，没有提交到服务器，也没有扣减库存。' : ''
  };
}

const ACTION_TEXT = {
  rules: '社区规则',
  offers: '今晚有什么饭',
  my_orders: '我的订单',
  contact_admin: '联系管理员'
};

function replyActions(reply, extra) {
  const actions = (reply.actions || []).map(id => {
    const text = extra.demo && id === 'rules' ? '怎么取餐' : ACTION_TEXT[id] || id;
    return { id, label: text, text };
  });
  if (extra.demo || extra.question !== '社区规则' || !['sources', 'fallback'].includes(reply.kind)) return actions;
  // 主题只发送问题。答案和可展开的来源均来自本小区后台。
  return [
    { id: 'posting', label: '发帖规定', text: '发帖有什么规定' },
    { id: 'privacy', label: '留言隐私', text: '匿名留言谁能看见我的房间号' },
    { id: 'handover', label: '现场交接', text: '赴约与现场交接有什么规定' },
    ...actions.filter(item => item.id !== 'rules')
  ];
}

function viewPostReferences(reply, demo) {
  if (demo || reply.kind !== 'text' || !Array.isArray(reply.postReferences)) return [];
  const seen = new Set();
  const references = [];
  for (const source of reply.postReferences) {
    if (!source || typeof source.postId !== 'string' || !/^[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}$/i.test(source.postId)) continue;
    if (typeof source.title !== 'string' || !source.title.trim() || typeof source.quote !== 'string' || !source.quote.trim()) continue;
    const postId = source.postId.toLowerCase();
    if (seen.has(postId)) continue;
    seen.add(postId);
    references.push({ postId, title: source.title, quote: source.quote, published: shortWhen(source.createdAt) });
    if (references.length === 3) break;
  }
  return references;
}

// 只从明确的查询回执还原选择。服务端增加标签后，旧客户端不得覆盖未知偏好。
const PREFERENCE_LABELS = ['不吃香菜', '偏好清淡', '不吃辣', '偏好素食'];
function preferenceEditor(question, reply) {
  if (question !== '我的偏好' || reply.kind !== 'text') return null;
  const match = /^已保存：(.+)。$/.exec(reply.text);
  if (!match && reply.text !== '还没有保存饮食偏好。') return null;
  const saved = match ? match[1].split('、') : [];
  if (saved.some(label => !PREFERENCE_LABELS.includes(label))) return null;
  const options = PREFERENCE_LABELS.map(label => ({ label, selected: saved.includes(label) }));
  const original = PREFERENCE_LABELS.filter(label => saved.includes(label)).join('、');
  return { options, original, selection: original };
}

function present(reply, extra = {}) {
  return {
    id: 'a-' + (reply.messageId || uuid()),
    role: 'assistant',
    kind: reply.kind,
    text: reply.text,
    messageId: reply.messageId,
    conversationId: reply.conversationId || '',
    citations: (reply.kind === 'fallback' ? [] : reply.citations || []).map((item, index) => ({
      ...item,
      key: (item.docId || 'cite') + ':' + (item.version || 0) + ':' + index,
      opened: false,
      body: '',
      note: '',
      missing: false
    })),
    postReferences: viewPostReferences(reply, extra.demo),
    offers: reply.kind === 'text' ? [] : (reply.offers || []).map(viewOffer),
    draft: reply.kind !== 'text' && reply.draft ? viewDraft(reply.draft) : null,
    orders: (reply.orders || []).map(viewOrder),
    actions: reply.kind === 'text' ? [] : replyActions(reply, extra),
    demo: !!extra.demo
  };
}

function isBooking(text) {
  const named = /番茄牛腩/.test(text);
  const qty = parseQty(text);
  const slot = /午餐|午饭|中午|晚餐|晚饭|晚上/.test(text);
  const verb = /订|预订|预定/.test(text);
  if (named && (qty != null || verb || slot)) return true;
  return verb && /饭|餐/.test(text) && (qty != null || slot);
}

function demoReply(session, text, now = Date.now(), contextTitle = '') {
  const messageId = session.pending ? session.pending.messageId : uuid();
  if (session.replies[messageId]) return session.replies[messageId];
  const conversationId = session.conversationId || uuid();
  const base = { conversationId, messageId, citations: [] };
  const raw = String(text || '').trim();
  let reply;
  if (/有什么饭|有什么餐|还有什么/.test(raw)) {
    reply = { ...base, kind: 'offers', text: '这些餐食当前可订，可以告诉我菜名、餐别和份数。', offers: [demoOffer(now)] };
  } else if (/我的订单|查看订单|订单状态|我订了什么/.test(raw)) {
    reply = {
      ...base,
      kind: 'orders',
      text: session.orders.length ? '这是你在本机的演示订单。' : '你还没有演示订单。',
      orders: session.orders.map(order => ({ ...order }))
    };
  } else if (/取餐|哪里取|哪儿取|怎么取/.test(raw)) {
    reply = {
      ...base,
      kind: 'sources',
      text: '番茄牛腩饭在北门取餐台自取。午餐 12:00，晚餐 18:00。',
      citations: [{
        docId: 'demo-pickup',
        version: 1,
        section: '取餐地点',
        title: '取餐与公共交接',
        quote: '请在公共交接点取餐，不要上门。'
      }]
    };
  } else if (/联系管理员/.test(raw)) {
    reply = { ...base, kind: 'text', text: '请在小区群联系管理员。演示数据不会替你发送消息。' };
  } else if (contextTitle && /这份餐|这条帖/.test(raw) && !/番茄牛腩/.test(contextTitle)) {
    reply = { ...base, kind: 'text', text: '「' + contextTitle + '」没有开启演示预订。取餐安排请看原帖。' };
  } else if (isBooking(raw) || (contextTitle && /番茄牛腩/.test(contextTitle) && /这份餐|预订/.test(raw))) {
    const qty = parseQty(raw);
    const slot = parseSlot(raw) || (/这份|预订/.test(raw) ? 'dinner' : '');
    if (!slot) reply = { ...base, kind: 'clarify', text: '要订番茄牛腩饭的午餐还是晚餐？' };
    else if (qty == null) reply = { ...base, kind: 'clarify', text: '要订几份' + slotLabel(slot) + '？每单 1 至 5 份。' };
    else if (qty < 1 || qty > 5 || !Number.isInteger(qty)) reply = { ...base, kind: 'clarify', text: '每单只能订 1 至 5 份。' };
    else {
      reply = {
        ...base,
        kind: 'draft',
        text: '请核对以下报价和取餐信息，线下结算。这是演示草稿，还没有扣库存。',
        draft: demoDraft({ slot, qty, source: 'agent' }, now)
      };
    }
  } else if (/确认|提交/.test(raw)) {
    reply = { ...base, kind: 'text', text: '请在报价卡上点「确认提交订单」。' };
  } else {
    reply = {
      ...base,
      kind: 'fallback',
      text: '演示数据里没有这条答案。可以问今晚有什么饭，或查看演示订单。',
      actions: ['offers', 'my_orders']
    };
  }
  session.conversationId = conversationId;
  session.replies[messageId] = reply;
  return reply;
}

function offerIdFor(post) {
  if (!post || post.offerId == null || post.offerId === '') return '';
  return String(post.offerId);
}

let staged = null;
function stage(card) { staged = card; }
function consume() {
  const value = staged;
  staged = null;
  return value;
}

module.exports = {
  DEV_OFFER_ID, uuid, yuan, slotLabel, blankSession, outgoing, remember,
  demoOffer, demoDraft, demoOrder, demoReply, present, viewOrder, viewDraft,
  offerIdFor, stage, consume, preferenceEditor
};
