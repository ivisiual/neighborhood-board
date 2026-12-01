// Compressed images live in a private collection. Only small previews travel with posts.
const { createHash } = require('crypto');
const maxPhotos = 9;
const day = 86400000;

function jpeg(value, maxBytes) {
  if (typeof value !== 'string' || value.length > 4 * Math.ceil(maxBytes / 3) ||
      !/^\/9j\/[A-Za-z0-9+/]*={0,2}$/.test(value)) return false;
  const bytes = Buffer.from(value, 'base64');
  return bytes.length <= maxBytes && bytes.length >= 4 && bytes[bytes.length - 2] === 255 && bytes[bytes.length - 1] === 217;
}

async function stage(db, user, draftId, input, now, check) {
  check(jpeg(input.image, 384 * 1024) && jpeg(input.thumb, 16 * 1024), '图片处理失败，请重新选择');
  check(typeof input.photoKey === 'string' && /^[a-zA-Z0-9_-]{8,80}$/.test(input.photoKey), '图片标识无效');
  const id = createHash('sha256').update(draftId).update(input.photoKey).update(input.image).digest('hex').slice(0, 32);
  const old = await db.get('postPhotos', id);
  if (!old || !old.attached) {
    await db.put('postPhotos', id, { owner: user, draftId, image: input.image,
      thumb: input.thumb, stagedUntil: now + day, attached: false });
  }
  return { id };
}

async function attach(db, user, draftId, ids, now, check) {
  check(Array.isArray(ids) && ids.length <= maxPhotos && new Set(ids).size === ids.length, '最多选择 9 张不同图片');
  const photos = [];
  for (const id of ids) {
    check(typeof id === 'string' && /^[0-9a-f]{32}$/.test(id), '图片编号无效');
    const photo = await db.get('postPhotos', id);
    check(photo && photo.owner === user && photo.draftId === draftId && !photo.attached && photo.stagedUntil > now,
      '图片已失效，请重新选择后发布');
    photos.push({ id, thumb: photo.thumb });
  }
  for (const { id } of photos) await db.update('postPhotos', id, { attached: true });
  return photos;
}

module.exports = { stage, attach };
