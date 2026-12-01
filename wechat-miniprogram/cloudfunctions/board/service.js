const { createHash, randomBytes } = require('crypto');
const photos = require('./photos');
const slots = ['lunch', 'dinner'];
const categories = ['idle', ...slots, 'meal', 'sams'];
function mealSlots(post) {
  return post.mealSlots || (slots.includes(post.category) ? [post.category] : []);
}
const noDeadline = 253402300799999;
const limit = 20;
class UserError extends Error {
  constructor(message, code = 'INVALID') { super(message); this.code = code; }
}
function requireThat(ok, message, code) {
  if (!ok)
    throw new UserError(message, code);
}
function field(value, max, name) {
  requireThat(typeof value === 'string' && value.trim() && value.trim().length <= max, '请填写' + name + '（最多 ' + max + ' 字）');
  return value.trim();
}
function commentPrivacy(input) {
  const { anonymous = false, building = '', room = '' } = input;
  requireThat(typeof anonymous === 'boolean', '请选择留言可见范围');
  requireThat(typeof building === 'string' && building.trim().length <= 24, '楼栋最多 24 字');
  requireThat(typeof room === 'string' && room.trim().length <= 16, '房间号最多 16 字');
  const fields = { anonymous };
  if (building.trim()) fields.building = building.trim();
  if (room.trim()) fields.room = room.trim();
  return fields;
}
function validId(value) {
  requireThat(typeof value === 'string' && /^[a-zA-Z0-9_-]{1,100}$/.test(value), '记录编号无效');
  return value;
}
function entryId(user, scope, key) {
  requireThat(typeof key === 'string' && /^[a-zA-Z0-9_-]{8,80}$/.test(key), '请重新提交');
  return createHash('sha256').update(JSON.stringify([user, scope, key])).digest('hex').slice(0, 32);
}
function pageResult(rows, project, key = 'sortKey') {
  const data = rows.slice(0, limit);
  return { items: data.map(project), next: rows.length > limit ? data[data.length - 1][key] : '' };
}
function state(post, now) {
  return post.status === 'open' && post.expiresAt <= now ? 'expired' : post.status;
}
function summary(post, user, now) {
  return { id: post._id, category: post.category, mealSlots: mealSlots(post), photoCount: post.photoCount || 0, cover: post.cover || '', title: post.title, author: post.author,
    price: post.price, day: post.day, expiresAt: post.expiresAt === noDeadline ? 0 : post.expiresAt,
    createdAt: post.createdAt, status: state(post, now), pinned: !!post.originalSortKey && state(post, now) === 'open', mine: post.owner === user };
}
function postFields(input, now) {
  requireThat(categories.includes(input.category), '请选择栏目');
  let category = input.category;
  const periods = mealSlots(input);
  requireThat(Array.isArray(periods) && periods.every(s => slots.includes(s)) &&
    periods.length === new Set(periods).size, '供应时段无效');
  if (category === 'meal') {
    requireThat(periods.length > 0, '请至少选择一个供应时段');
    if (periods.length === 1) category = periods[0];
  } else {
    requireThat(slots.includes(category) ? periods.length === 1 && periods[0] === category : periods.length === 0, '供应时段与栏目不符');
  }
  const title = field(input.title, 48, '标题');
  const body = field(input.body, 1200, '详情');
  const price = input.price == null ? '' : input.price;
  requireThat(typeof price === 'string' && (!price || /^\d{1,6}(\.\d{1,2})?$/.test(price)), '价格最多六位整数和两位小数');
  const expiresAt = category === 'idle' ? noDeadline : input.expiresAt;
  requireThat(Number.isSafeInteger(expiresAt) && expiresAt > now && expiresAt <= noDeadline, '截止时间须晚于当前时间');
  let day = '';
  if (periods.length) {
    day = input.day;
    requireThat(typeof day === 'string' && /^\d{4}-\d\d-\d\d$/.test(day), '请选择供应日期');
    const date = new Date(day + 'T00:00:00Z');
    requireThat(Number.isFinite(+date) && date.toISOString().slice(0, 10) === day, '供应日期无效');
    requireThat(new Date(expiresAt + 8 * 3600000).toISOString().slice(0, 10) <= day, '截单时间不能晚于供应日');
  }
  return { category, mealSlots: slots.filter(s => periods.includes(s)), title, body, price, day, expiresAt };
}
function service(store, options = {}) {
  const admins = new Set(options.admins || []);
  const superAdmins = new Set(options.superAdmins || []);
  function role(id, member) {
    if (superAdmins.has(id)) return 'super';
    if (admins.has(id) || (member?.status === 'approved' && member.role === 'admin')) return 'admin';
    return 'resident';
  }
  const clock = options.clock || Date.now;
  const mutations = new Set(['apply', 'review', 'setAdmin', 'setPin', 'publish', 'comment', 'close', 'hide', 'removeComment', 'setReminder', 'stagePhoto']);
  return async function handle(user, action, input = {}) {
    // A privacy-aware client must fail closed if it reaches an older deployment.
    if (action === 'publishWithMedia') action = 'publish';
    const publicAlias = action === 'commentWithPublicAlias';
    if (publicAlias || action === 'commentWithPrivacy') action = 'comment';
    requireThat(user, '请从微信打开小程序', 'AUTH');
    async function run(db) {
      const now = clock();
      const member = await db.get('members', user);
      const myRole = role(user, member);
      const admin = myRole !== 'resident';
      const approved = admin || member?.status === 'approved';
      if (action === 'session')
        return { templateId: approved ? options.templateId || '' : '', status: admin ? 'approved' : member?.status || 'new', admin, role: myRole,
          name: member?.name || (admin ? '管理员' : ''), building: member?.building || '' };
      if (action === 'apply') {
        requireThat(!admin && (!member || member.status === 'rejected'), '当前状态无法重复申请');
        await db.put('members', user, { name: field(input.name, 24, '群昵称'), building: field(input.building, 24, '楼栋'),
          source: input.source === 'invite' ? 'invite' : 'direct', status: 'pending', appliedAt: now });
        return { metric: input.source === 'invite' ? 'invite_application' : 'direct_application' };
      }
      requireThat(approved, '请先通过住户审核', 'MEMBERSHIP');
      if (['members', 'review', 'hide', 'removeComment', 'setPin', 'stats', 'setAdmin'].includes(action))
        requireThat(admin, '仅管理员可操作', 'DENIED');
      if (action === 'stats') {
        const [pending, approvedMembers, activePosts, visiblePosts, inviteMembers] = await Promise.all([
          db.count('members', { status: 'pending' }), db.count('members', { status: 'approved' }),
          db.count('posts', { status: 'open', afterNow: now }), db.count('posts', { visible: true }),
          db.count('members', { source: 'invite', status: 'approved' })
        ]);
        return { pending, approvedMembers, activePosts, visiblePosts, inviteMembers };
      }
      if (action === 'members') {
        requireThat(['pending', 'approved'].includes(input.status), '状态无效');
        const rows = await db.list('members', { status: input.status }, input.cursor, '_id', limit + 1);
        return { role: myRole, ...pageResult(rows, m => ({
          id: m._id, name: m.name, building: m.building, status: m.status, role: role(m._id, m),
          admin: role(m._id, m) !== 'resident', fixed: admins.has(m._id) || superAdmins.has(m._id)
        }), '_id') };
      }
      if (action === 'setAdmin') {
        requireThat(myRole === 'super', '仅超级管理员可调整管理员', 'DENIED');
        const id = validId(input.id);
        const target = await db.get('members', id);
        requireThat(target?.status === 'approved' && !admins.has(id) && !superAdmins.has(id), '仅可调整已通过且未由环境配置的住户');
        requireThat(['admin', 'resident'].includes(input.role), '角色无效');
        await db.update('members', id, { role: input.role, roleChangedBy: user, roleChangedAt: now });
        return {};
      }
      if (action === 'review') {
        const id = validId(input.id);
        const target = await db.get('members', id);
        const from = { approved: 'pending', rejected: 'pending', blocked: 'approved' };
        requireThat((role(id, target) === 'resident' || input.status === 'approved') && Object.hasOwn(from, input.status) && target?.status === from[input.status], '申请状态已变化或对方是管理员，请刷新');
        await db.update('members', id, { status: input.status, reviewedAt: now, reviewedBy: user });
        return {};
      }
      if (action === 'feed') {
        const where = input.mine === true ? { owner: user, visible: true } : { status: 'open', afterNow: now };
        if (input.category) {
          requireThat(input.category === 'meal' || categories.includes(input.category), '栏目无效');
          where.category = input.category === 'meal' ? ['lunch', 'dinner', 'meal'] : slots.includes(input.category) ? [input.category, 'meal'] : input.category;
        }
        const rows = await db.list('posts', where, input.cursor, 'sortKey', limit + 1);
        return pageResult(rows, p => summary(p, user, now));
      }
      const author = member?.name || '管理员';
      const sortKey = String(now).padStart(14, '0') + '-' + randomBytes(8).toString('hex');
      if (action === 'stagePhoto') {
        return photos.stage(db, user, entryId(user, 'post', input.key), input, now, requireThat);
      }
      if (action === 'publish') {
        const id = entryId(user, 'post', input.key);
        if (!await db.get('posts', id)) {
          const noticeGrant = options.templateId && input.templateId === options.templateId ? id : '';
          const fields = postFields(input, now);
          const attached = await photos.attach(db, user, id, input.photos ?? [], now, requireThat);
          await db.put('posts', id, { ...fields, photos: attached, photoCount: attached.length, cover: attached[0]?.thumb || '', noticeGrant, noticeTemplate: noticeGrant ? options.templateId : '', owner: user, author, status: 'open', visible: true, createdAt: now, sortKey });
          return { id, metric: 'post_published' };
        }
        return { id };
      }
      const id = validId(input.id);
      const post = await db.get('posts', id);
      requireThat(post && post.visible, '帖子已下架或不存在', 'GONE');
      if (action === 'setPin') {
        requireThat(typeof input.enabled === 'boolean' && state(post, now) === 'open', '只能调整进行中帖子的置顶状态');
        if (input.enabled !== !!post.originalSortKey) {
          const sortKey = input.enabled ? '9' + String(now).padStart(14, '0') + '-' + id : post.originalSortKey;
          await db.update('posts', id, { originalSortKey: input.enabled ? post.sortKey : '', sortKey, pinChangedBy: user, pinChangedAt: now });
        }
        return {};
      }
      if (action === 'viewPhoto') {
        const index = input.index;
        requireThat(Number.isInteger(index) && index >= 0 && index < (post.photos?.length || 0), '图片不存在');
        const photo = await db.get('postPhotos', post.photos[index].id);
        requireThat(photo?.attached && photo.draftId === id, '图片不存在');
        return { image: photo.image };
      }
      if (action === 'setReminder') {
        requireThat(post.owner === user, '仅发布者可以设置本帖提醒', 'DENIED');
        requireThat(typeof input.enabled === 'boolean', '提醒设置无效');
        if (!input.enabled) {
          await db.update('posts', id, { noticeGrant: '' });
          return {};
        }
        requireThat(state(post, now) === 'open', '帖子已结束');
        requireThat(options.templateId && input.templateId === options.templateId, '提醒模板不可用，请刷新后重试');
        const grant = entryId(user, id, input.key);
        if (post.lastNoticeGrant !== grant)
          await db.update('posts', id, { noticeGrant: grant, lastNoticeGrant: grant, noticeTemplate: options.templateId });
        return {};
      }
      if (action === 'detail') {
        const privileged = admin || post.owner === user;
        const filter = { postId: id, commentReader: privileged ? null : user };
        const rows = await db.list('comments', filter, input.cursor, 'sortKey', limit + 1);
        return { post: { ...summary(post, user, now), thumbnails: (post.photos || []).map(photo => photo.thumb), body: post.body,
          ...(post.owner === user ? { reminderOn: !!post.noticeGrant && post.noticeTemplate === options.templateId, templateId: options.templateId || '' } : {}) }, admin, ...pageResult(rows, c => {
            const mayIdentify = privileged || c.owner === user;
            const masked = c.anonymous === true && !mayIdentify;
            return {
              id: c._id, author: masked ? '匿名住户' : c.author, body: c.body, createdAt: c.createdAt,
              isAuthor: !masked && c.owner === post.owner, anonymous: c.anonymous === true,
              ...(mayIdentify ? { building: c.building || '', room: c.room || '',
                privateOnly: c.privateVisible === true } : {})
            };
          }) };
      }
      if (action === 'comment') {
        const cid = entryId(user, id, input.key);
        const existing = await db.get('comments', cid);
        if (existing) return { id: cid, pending: existing.noticeState === 'pending' };
        requireThat(state(post, now) === 'open', '帖子已结束，无法留言');
        const pending = !!(options.templateId && post.noticeTemplate === options.templateId && post.noticeGrant && post.owner !== user);
        const notice = pending ? { noticeGrant: post.noticeGrant, noticeState: 'pending' } : {};
        const privacy = commentPrivacy(input);
        await db.put('comments', cid, { ...notice, ...privacy, postId: id, owner: user, author, body: field(input.body, 400, '留言'),
          createdAt: now, sortKey, visible: !privacy.anonymous,
          ...(privacy.anonymous ? { [publicAlias ? 'anonymousVisible' : 'privateVisible']: true } : {}) });
        return { id: cid, pending, metric: 'comment_created' };
      }
      if (action === 'close' || action === 'hide') {
        requireThat(admin || post.owner === user, '只能结束自己的帖子', 'DENIED');
        if (action === 'close') {
          requireThat(state(post, now) === 'open', '帖子已结束');
          await db.update('posts', id, { status: 'closed', closedAt: now, ...(post.originalSortKey ? { sortKey: post.originalSortKey, originalSortKey: '' } : {}) });
        }
        else
          await db.update('posts', id, { status: 'hidden', visible: false, hiddenBy: user, hiddenAt: now });
        return {};
      }
      if (action === 'removeComment') {
        const cid = validId(input.commentId);
        const c = await db.get('comments', cid);
        requireThat(c && c.postId === id, '留言不存在');
        await db.update('comments', cid, { visible: false, privateVisible: false, anonymousVisible: false, hiddenBy: user, hiddenAt: now });
        return {};
      }
      throw new UserError('未知操作');
    }
    const result = mutations.has(action) ? await store.transaction(run) : await run(store);
    if (result.metric) {
      if (options.recordEvent) options.recordEvent(result.metric);
      delete result.metric;
    }
    if (action !== 'comment') return result;
    const { id, pending } = result;
    if (pending) {
      try { await options.deliver(id); }
      catch (e) { console.warn('Reminder dispatch interrupted', e.code || 'UNKNOWN'); }
    }
    return { id };
  };
}
module.exports = { service, UserError };
