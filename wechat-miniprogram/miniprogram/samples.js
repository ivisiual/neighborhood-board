const config = require('./config');
const { readRuntime } = require('./wx-runtime');

function available() {
  if (config.env || config.offlineDemo !== true) return false;
  const { platform, version } = readRuntime();
  return platform === 'devtools' && (!version || version === 'develop');
}

function posts() {
  const now = Date.now();
  const tomorrow = new Date(now + 32 * 3600000).toISOString().slice(0, 10);
  const cutoff = Date.parse(tomorrow + 'T10:30:00+08:00');
  return [
    { id: 'sample-meal', category: 'meal', mealSlots: ['lunch', 'dinner'], title: '番茄牛腩饭',
      author: '阿棠', price: '18', body: '番茄慢炖牛腩配米饭。午餐 12:00、晚餐 18:00 在北门自取，需要少辣可以留言。', day: tomorrow, expiresAt: cutoff },
    { id: 'sample-idle', category: 'idle', title: '实木儿童摇摇马', author: '周禾',
      price: '60', body: '木面有几处轻微使用痕迹。周末可以到小区中庭看实物，当面交接。' },
    { id: 'sample-group', category: 'sams', title: '一起拼山姆的黄油面包', author: '小梨',
      price: '', body: '一盒十二个，想和邻居按六个一份分。按小票分摊，采购后在南门取。', expiresAt: cutoff }
  ].map((p, i) => Object.assign({ status: 'open', createdAt: now - (i + 1) * 3600000 }, p));
}

const ownPostsKey = 'linliji.sample.owned';
const membersKey = 'linliji.sample.members';
const demoMembers = [
  { id: 'demo-chen', name: '陈望', building: '3 栋', status: 'pending' },
  { id: 'demo-yu', name: '小雨', building: '6 栋', status: 'pending', source: 'invite' },
  { id: 'demo-man', name: '小满', building: '2 栋', status: 'approved' }
];

function ensureAvailable() {
  if (!available()) throw new Error('请在本地示例大厅中打开帖子');
}

function ownIds() {
  ensureAvailable();
  return wx.getStorageSync(ownPostsKey) || [];
}

function readOwn(id) {
  const post = wx.getStorageSync('linliji.sample.post.' + id);
  if (post && post.status === 'open' && post.expiresAt && post.expiresAt <= Date.now())
    return { ...post, status: 'expired' };
  return post;
}

function findPost(id) {
  const post = ownIds().includes(id) ? readOwn(id) : posts().find(p => p.id === id);
  if (!post) throw new Error('未找到这条示例帖子');
  return { ...post, pinned: post.status === 'open' && pins().includes(id) };
}

function pins() { return wx.getStorageSync('linliji.sample.pins') || []; }
function setPin(id, enabled) {
  const post = findPost(id);
  if (post.status !== 'open') throw new Error('帖子已结束');
  if (post.pinned === enabled) return;
  const rest = pins().filter(key => key !== id);
  wx.setStorageSync('linliji.sample.pins', enabled ? [id, ...rest] : rest);
}

function page(rows, cursor) {
  const offset = cursor ? rows.findIndex(row => row.id === cursor) + 1 : 0;
  const items = cursor && !offset ? [] : rows.slice(offset, offset + 20);
  const next = items.length && offset + items.length < rows.length ? items[items.length - 1].id : '';
  return { items, next };
}

function feed(filters) {
  const {mine, category, cursor} = filters;
  const owned = ownIds().map(readOwn).filter(Boolean);
  const rows = mine ? owned : [...owned, ...posts()].filter(p => p.status === 'open');
  const order = pins();
  const ranked = rows.map(p => ({ ...p, pinned: p.status === 'open' && order.includes(p.id) }));
  ranked.sort((a, b) => Number(b.pinned) - Number(a.pinned) || (a.pinned ? order.indexOf(a.id) - order.indexOf(b.id) : 0));
  const result = page(ranked.filter(p => (!category || p.category === category) && require('./post-filters').matches(p, filters)), cursor);
  result.items = result.items.map(({ body, thumbnails, ...summary }) => ({ ...summary, cover: thumbnails?.[0] || '' }));
  return result;
}

function publish(fields, requestKey, photos) {
  const ids = ownIds();
  const id = 'local-' + requestKey;
  if (ids.includes(id)) return { id };
  if (photos.length > 9) throw new Error('最多可以发布 9 张图片');
  const postKey = 'linliji.sample.post.' + id;
  const post = { ...fields, title: fields.title.trim(), body: fields.body.trim(),
    day: fields.category === 'meal' ? fields.day : '', expiresAt: fields.category === 'idle' ? 0 : fields.expiresAt,
    id, author: '我（示例住户）', mine: true, status: 'open', createdAt: Date.now(),
    photoCount: photos.length, thumbnails: photos.map(p => p.thumb) };
  const written = [];
  try {
    photos.forEach((photo, index) => {
      const photoKey = 'linliji.sample.photo.' + id + '.' + index;
      wx.setStorageSync(photoKey, photo.image);
      written.push(photoKey);
    });
    wx.setStorageSync(postKey, post);
    written.push(postKey);
    wx.setStorageSync(ownPostsKey, [id, ...ids]);
  } catch (e) {
    written.forEach(key => wx.removeStorageSync(key));
    throw new Error('示例帖子未能保存，请检查模拟器存储空间后重试');
  }
  return { id };
}

function viewPhoto(id, index) {
  const post = findPost(id);
  if (Number.isInteger(index) && index >= 0 && index < post.photoCount) {
    const image = wx.getStorageSync('linliji.sample.photo.' + id + '.' + index);
    if (image) return { image };
  }
  throw new Error('示例图片不存在');
}

function closePost(id) {
  const post = findPost(id);
  if (!post.mine || post.status !== 'open') throw new Error('只能结束自己正在进行的帖子');
  wx.setStorageSync('linliji.sample.post.' + id, { ...post, status: 'closed' });
}

function localThread(id) {
  const post = findPost(id);
  const storageKey = 'linliji.sample.comments.' + post.id;
  const comments = wx.getStorageSync(storageKey) || [];
  if (!Array.isArray(comments)) throw new Error('本地示例留言暂时无法读取');
  return { post, storageKey, comments };
}

function detail(id, cursor) {
  const { post, comments } = localThread(id);
  return { post, ...page(comments, cursor), admin: false };
}

function addComment(id, payload, requestKey) {
  const { post, storageKey, comments } = localThread(id);
  if (comments.some(c => c.id === requestKey)) return;
  if (post.status !== 'open') throw new Error('帖子已结束，无法留言');
  const comment = { ...payload, id: requestKey, author: '我（示例住户）', isAuthor: !!post.mine, createdAt: Date.now() };
  try {
    wx.setStorageSync(storageKey, [comment, ...comments]);
  } catch (e) {
    throw new Error('示例留言未能保存，请检查模拟器存储后重试');
  }
}

function localMembers() {
  ensureAvailable();
  return wx.getStorageSync(membersKey) || demoMembers;
}

function members(status) {
  return { role: 'super', items: localMembers().filter(m => m.status === status).map(m => ({ ...m, admin: m.role === 'admin' })), next: '' };
}

function setAdmin(id, role) {
  const rows = localMembers();
  if (!rows.some(m => m.id === id && m.status === 'approved') || !['admin', 'resident'].includes(role))
    throw new Error('仅可调整已通过的住户');
  wx.setStorageSync(membersKey, rows.map(m => m.id === id ? { ...m, role } : m));
}

function stats() {
  const rows = localMembers();
  const all = posts().concat(ownIds().map(readOwn).filter(Boolean));
  return { pending: rows.filter(m => m.status === 'pending').length, approvedMembers: rows.filter(m => m.status === 'approved').length,
    activePosts: all.filter(p => p.status === 'open').length, visiblePosts: all.length,
    inviteMembers: rows.filter(m => m.status === 'approved' && m.source === 'invite').length };
}

function review(id, status) {
  const rows = localMembers();
  const target = rows.find(m => m.id === id);
  const from = { approved: 'pending', rejected: 'pending', blocked: 'approved' };
  if (!target || target.role === 'admin' || target.status !== from[status]) throw new Error('申请状态已变化，请刷新');
  wx.setStorageSync(membersKey, rows.map(m => m.id === id ? { ...m, status } : m));
}

module.exports = { available, posts, detail, addComment, feed, publish, viewPhoto, closePost, members, review, setAdmin, setPin, stats };
