const cloud = require('wx-server-sdk');
const { service, UserError } = require('./service');
const { reminders, wechatSender } = require('./reminders');
cloud.init({ env: cloud.DYNAMIC_CURRENT_ENV });
const database = cloud.database({ throwOnNotFound: false });
function filtersFor(filters) {
  const where = { ...filters };
  if (Array.isArray(where.category)) where.category = database.command.in(where.category);
  if (where.afterNow !== undefined) {
    where.expiresAt = database.command.gt(where.afterNow);
    delete where.afterNow;
  }
  return where;
}
function adapter(client) {
  return {
    async get(collection, id) {
      try {
        return (await client.collection(collection).doc(id).get()).data || null;
      } catch (e) {
        if (/document(?:\.get:fail)?\s+(?:does not exist|not found)|document with _id .* does not exist/i.test(e.errMsg || e.message))
          return null;
        throw e;
      }
    },
    put: (col, id, data) => client.collection(col).doc(id).set({ data }),
    update: (col, id, data) => client.collection(col).doc(id).update({ data }),
    async count(col, filters) {
      return (await client.collection(col).where(filtersFor(filters)).count()).total;
    },
    async list(col, filters, cursor, key, limit) {
      const where = filtersFor(filters);
      if (cursor) {
        if (typeof cursor !== 'string' || cursor.length > 120)
          throw new UserError('分页参数无效');
        where[key] = database.command.lt(cursor);
      }
      let query = where;
      if (where.commentReader !== undefined) {
        const reader = where.commentReader;
        delete where.commentReader;
        const command = database.command;
        const privateRows = reader === null ? { privateVisible: true } : { privateVisible: true, owner: reader };
        query = command.and([where, command.or([{ visible: true }, { anonymousVisible: true }, privateRows])]);
      }
      let list = client.collection(col).where(query).orderBy(key, 'desc').limit(limit);
      if (col === 'posts') list = list.field({ photos: false, body: false });
      return (await list.get()).data;
    }
  };
}
const store = adapter(database);
store.transaction = work => database.runTransaction(tx => work(adapter(tx)));
const admins = (process.env.ADMIN_OPENIDS || '').split(',').map(x => x.trim()).filter(Boolean);
const superAdmins = (process.env.SUPER_ADMIN_OPENIDS || '').split(',').map(x => x.trim()).filter(Boolean);
const notifier = wechatSender(cloud.openapi, process.env);
const worker = reminders(store, { admins: new Set([...admins, ...superAdmins]), clock: Date.now, ...notifier });
const handler = service(store, { admins, superAdmins, templateId: notifier.templateId, deliver: worker.deliver,
  recordEvent: event => console.info(JSON.stringify({ event })) });
const actions = new Set(['session', 'apply', 'members', 'review', 'setAdmin', 'setPin', 'stats', 'feed', 'detail', 'publish', 'publishWithMedia', 'comment', 'commentWithPrivacy', 'commentWithPublicAlias', 'stagePhoto', 'viewPhoto', 'close', 'hide', 'removeComment', 'setReminder']);
exports.main = async (event) => {
  const started = Date.now();
  let action = actions.has(event.action) ? event.action : 'unknown';
  let result = 'ok';
  try {
    const { OPENID } = cloud.getWXContext();
    if (!OPENID && event.Type === 'Timer' && event.TriggerName === 'pendingReminders') {
      action = 'pendingReminders';
      await worker.sweep();
      await database.collection('postPhotos').where({ attached: false, stagedUntil: database.command.lt(Date.now()) }).remove();
      return { ok: true };
    }
    const data = await handler(OPENID, event.action, event.data || {});
    return { ok: true, data };
  } catch (e) {
    result = e instanceof UserError ? e.code : 'SERVER';
    if (e instanceof UserError)
      return { ok: false, code: e.code, message: e.message };
    return { ok: false, code: 'SERVER', message: '服务暂时不可用，请稍后重试' };
  } finally {
    console.info(JSON.stringify({ event: 'board_request', action, result, durationMs: Date.now() - started }));
  }
};
