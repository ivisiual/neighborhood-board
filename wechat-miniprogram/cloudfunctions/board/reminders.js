// Only a confirmed claim may call WeChat. Replayed comments and timer runs share this path.
function reminders(store, { admins, clock, send, templateId }) {
  async function deliver(id) {
    const target = await store.transaction(async db => {
      const comment = await db.get('comments', id);
      if (comment?.noticeState !== 'pending') return;
      const post = await db.get('posts', comment.postId);
      const owner = post && await db.get('members', post.owner);
      const eligible = send && post?.visible && post.status === 'open' && post.expiresAt > clock()
        && post.noticeTemplate === templateId && (comment.visible || comment.anonymousVisible || comment.privateVisible) && comment.owner !== post.owner && comment.noticeGrant === post.noticeGrant
        && (admins.has(post.owner) || owner?.status === 'approved');
      if (!eligible) {
        await db.update('comments', id, { noticeState: 'cancelled' });
        return;
      }
      await db.update('posts', post._id, { noticeGrant: '' });
      await db.update('comments', id, { noticeState: 'sending' });
      return { owner: post.owner, postId: post._id, createdAt: comment.createdAt };
    });
    if (!target) return;
    let noticeState = 'sent';
    try {
      await send(target);
    } catch (e) {
      // A timeout can occur after delivery. Never send the same claimed message twice.
      noticeState = 'failed';
      console.warn('WeChat reminder failed', e.errCode || e.code || 'UNKNOWN');
    }
    await store.update('comments', id, { noticeState });
  }
  async function sweep() {
    const rows = await store.list('comments', { noticeState: 'pending' }, '', 'sortKey', 20);
    for (const row of rows) await deliver(row._id);
  }
  return { deliver, sweep };
}

// The exact template and its keyword numbers belong to the operator's AppID.
function wechatSender(openapi, env) {
  const templateId = env.COMMENT_TEMPLATE_ID;
  if (!templateId) return {};
  let fields;
  try { fields = JSON.parse(env.COMMENT_TEMPLATE_FIELDS || '{}'); } catch { return {}; }
  if (!fields || typeof fields !== 'object' || Array.isArray(fields)) return {};
  const entries = Object.entries(fields);
  if (!entries.length || !entries.every(([name, source]) =>
    (/^thing\d+$/.test(name) && ['event', 'hint'].includes(source)) ||
    (/^time\d+$/.test(name) && source === 'time'))) return {};
  async function send({ owner, postId, createdAt }) {
    const time = new Date(createdAt + 8 * 3600000).toISOString().slice(0, 16).replace('T', ' ');
    const values = { event: '邻里帖子有新留言', hint: '点此查看帖子并回复', time };
    const data = Object.fromEntries(entries.map(([name, source]) => [name, { value: values[source] }]));
    const result = await openapi.subscribeMessage.send({
      touser: owner, templateId, page: 'pages/detail/index?id=' + postId,
      miniprogramState: env.MINIPROGRAM_STATE || 'formal', data
    });
    if (result.errCode || result.errcode) throw Object.assign(new Error('WeChat send failed'), { code: result.errCode || result.errcode });
  }
  return { templateId, send };
}
module.exports = { reminders, wechatSender };
