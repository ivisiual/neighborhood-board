// Java 住户接口与原生信息板共用的展示字段。
const java = require('./java-client');

function query(path, filters) {
  const parts = Object.entries(filters).filter(([, value]) => value !== '' && value != null && value !== false);
  return path + (parts.length ? '?' + parts.map(([key, value]) => key + '=' + encodeURIComponent(value)).join('&') : '');
}
function postPath(id) { return '/api/v1/posts/' + encodeURIComponent(id); }
function photo(photoId, variant) {
  return java.request('GET', '/api/v1/photos/' + encodeURIComponent(photoId) + '?variant=' + variant,
    undefined, undefined, false, { responseType: 'arraybuffer' });
}
async function thumb(ref) {
  try { return await photo(ref.photoId, 'thumbnail'); }
  catch (err) {
    if (err.status === 401 || err.status === 403 || err.code === 'SESSION') throw err;
    return '';
  }
}
function postView(post) {
  const photos = post.photos || [];
  return { id: post.postId, category: post.category, subtype:post.subtype || '', title: post.title, body: post.body, status: post.state,
    price: post.displayPriceFen == null ? '' : String(post.displayPriceFen / 100), mealSlots: post.slots || [],
    day: post.serviceDate, expiresAt: Date.parse(post.cutoffAt) || 0, createdAt: Date.parse(post.createdAt),
    author: post.authorLabel || '', pinned: post.pinned, mine: post.mine, version: post.version,
    photoCount: photos.length, photoIds: photos.map(ref => ref.photoId), offerId: post.offer?.offerId || '',
    offer: post.offer || null };
}
async function feed(filters) {
  const result = await java.request('GET', query('/api/v1/posts', filters));
  const items = await Promise.all(result.items.map(async post => ({
    ...postView(post), coverSrc: post.photos?.length ? await thumb(post.photos[0]) : ''
  })));
  return { items, next: result.nextCursor || '' };
}
function detailUnavailable(error) {
  return ['GONE','MEMBERSHIP','SESSION'].includes(error.code) || [401,403,404,410].includes(error.status);
}

// 明确不可见时立即拒绝。临时错误要等待另一项结果，以免掩盖下架或撤权。
function readDetailPart(request) {
  return request.then(value => ({value}), error => {
    if (detailUnavailable(error)) throw error;
    return {error};
  });
}

async function detail({ id, cursor }) {
  const path = postPath(id);
  const [postResult, commentResult] = await Promise.all([
    readDetailPart(getPost(id)),
    readDetailPart(java.request('GET', query(path + '/comments', {cursor})))
  ]);
  if (postResult.error || commentResult.error) throw postResult.error || commentResult.error;
  const post = postResult.value;
  const comments = commentResult.value;
  const thumbnails = await Promise.all((post.photos || []).map(thumb));
  return { post: {...postView(post), thumbnails}, admin: false, next: comments.nextCursor || '',
    items: comments.items.map(c => ({id:c.commentId, body:c.body, author:c.authorLabel, anonymous:c.visibility==='anonymous',
      privateOnly:c.visibility==='legacy_private', createdAt:Date.parse(c.createdAt)})) };
}
function commentIdentity(id) { return java.request('GET','/api/v1/comments/'+encodeURIComponent(id)); }
function addComment(data) {
  const {body, anonymous, building, room} = data;
  return java.request('POST',postPath(data.id)+'/comments',
    {body, visibility:anonymous?'anonymous':'public', ...(building?{building}:{}), ...(room?{room}:{})},data.key);
}
function priceInFen(value) {
  if (!/^\d{1,6}(\.\d{1,2})?$/.test(value)) return null;
  const [yuan, fraction = ''] = String(value).split('.');
  return Number(yuan) * 100 + Number((fraction + '00').slice(0, 2));
}
async function publish(data) {
  const displayPriceFen = priceInFen(data.price);
  if (data.price && displayPriceFen === null) throw Error('请输入有效价格，最多两位小数');
  const body = {category:data.category, title:data.title.trim(), body:data.body.trim(), photoIds:data.photos || [],
    displayPriceFen};
  if (data.subtype && data.category !== 'meal') body.subtype = data.subtype;
  if (data.offer && data.category === 'meal') body.offer = data.offer;
  if(data.category==='meal'){body.serviceDate=data.day;body.slots=data.mealSlots;}
  if(data.category!=='idle')body.cutoffAt=new Date(data.expiresAt).toISOString();
  const post=await java.request('POST','/api/v1/posts',body,data.key);
  if (!post?.postId) throw new Error('未收到帖子编号，请重试确认发布结果。');
  return {id:post.postId};
}
function openOffer(id, terms, requestKey) {
  return java.request('POST',postPath(id)+'/offer',terms,requestKey);
}
function getPost(id) { return java.request('GET',postPath(id)); }
async function stagePhoto(path, key) {
  const ref = await java.request('POST','/api/v1/photos',undefined,key,false,{filePath:path});
  if (!ref?.photoId) throw new Error('未收到图片编号，请重新上传。');
  return ref;
}
async function canPublish() {
  try {
    const allow = await java.request('OPTIONS', '/api/v1/posts');
    return typeof allow !== 'string' || !allow || allow.split(',').some(method => method.trim().toUpperCase() === 'POST');
  } catch (err) {
    // 部分网关不提供 Allow，这种情况下交给实际的发布请求判断。
    return err.status !== 404 && err.status !== 501;
  }
}
function close({id,version}) { return java.request('POST',postPath(id)+'/close',{version}); }
function offer(id) { return java.request('GET','/api/v1/offers/'+encodeURIComponent(id)); }

module.exports = { feed, detail, detailUnavailable, photo, commentIdentity, addComment, priceInFen, publish, openOffer, getPost, stagePhoto, canPublish, close, offer };
