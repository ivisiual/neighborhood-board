const { canvasFor } = require('./photo-tools');
const { key } = require('./ui');

const fallback = '/assets/share.png';
const titles = { idle: '闲置转让', meal: '邻里餐食', sams: '邻里拼单' };

// Java UUIDs and cloud entry IDs are the only data passed through a shared route.
function detailPath(id) {
  if (typeof id !== 'string' || !/^(?:[a-f0-9]{32}|[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12})$/i.test(id)) return '';
  return '/pages/detail/index?id=' + id;
}

function openPost(post, id) {
  return !!(post && post.id === id && detailPath(id) && post.status === 'open' &&
    Object.prototype.hasOwnProperty.call(titles, post.category) && (!post.expiresAt || post.expiresAt > Date.now()));
}

function card(post, id, cover) {
  if (!openPost(post, id)) {
    return { title: '邀请你加入邻里集', path: '/pages/gate/index?source=invite', imageUrl: fallback };
  }
  return { title: '邻里集 · ' + titles[post.category], path: detailPath(id), imageUrl: cover || fallback };
}

// Use only a thumbnail the resident already received. Decode it locally so no
// private API URL, access token, EXIF data or raw data URI reaches the card.
async function prepareCover(page, src, current, cancelled) {
  const match = /^data:image\/(jpeg|png|webp);base64,([A-Za-z0-9+/]+=*)$/.exec(src);
  if (!match || !wx.env?.USER_DATA_PATH) return '';
  const canvas = await canvasFor(page);
  if (!current()) return '';
  const fs = wx.getFileSystemManager();
  const filePath = wx.env.USER_DATA_PATH + '/cover-' + key() + '.' + (match[1] === 'jpeg' ? 'jpg' : match[1]);
  try {
    await new Promise((success, fail) => fs.writeFile({ filePath, data: match[2], encoding:'base64', success, fail }));
    if (!current()) return '';
    const image = canvas.createImage();
    const decoded = new Promise((resolve, reject) => {
      image.onload = resolve;
      image.onerror = reject;
      image.src = filePath;
    });
    await Promise.race([decoded, cancelled]);
    if (!current() || !image.width || !image.height) return '';
    const width = 500, height = 400;
    const scale = Math.max(width / image.width, height / image.height);
    const w = image.width * scale, h = image.height * scale;
    canvas.width = width;
    canvas.height = height;
    const ctx = canvas.getContext('2d');
    ctx.fillStyle = '#fffefa';
    ctx.fillRect(0, 0, width, height);
    ctx.drawImage(image, (width - w) / 2, (height - h) / 2, w, h);
    // The native share sheet can hide the page before it has copied this JPEG.
    // Let WeChat manage the exported temp file. Delete only the decoding input.
    return new Promise((resolve, fail) => wx.canvasToTempFilePath({
      canvas, width, height, destWidth: width, destHeight: height, fileType:'jpg', quality:0.9,
      success: result => resolve(result.tempFilePath || ''), fail
    }));
  } finally {
    fs.unlink({ filePath, fail: () => {} });
  }
}

module.exports = { detailPath, openPost, card, prepareCover };
