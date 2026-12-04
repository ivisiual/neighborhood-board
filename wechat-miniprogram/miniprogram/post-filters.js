const subtypes = {
  idle: [['furniture','家具家电'],['digital','数码'],['kids','母婴玩具'],['books','图书'],['daily','生活用品'],['other','其他']],
  sams: [['food','食品生鲜'],['daily','日用品'],['other','其他']],
  meal: [['lunch','午餐'],['dinner','晚餐']]
};
const dateLabels = { idle:'发布日期', meal:'供应日期', sams:'截单日期' };
function choices(category, forPublish = false) {
  const all = [['', forPublish ? '暂不分类' : '不限'], ...(subtypes[category] || [])];
  if (!forPublish && category !== 'meal') all.push(['unclassified','未分类']);
  return all.map(([id,label]) => ({id,label}));
}
function emptyFilters() { return {min:'',max:'',date:'',type:''}; }
function queryFor(category, form) {
  const params = {};
  for (const [field, param] of [['min','minPriceFen'],['max','maxPriceFen']]) {
    const value = form[field].trim();
    if (!value) continue;
    if (!/^\d{1,7}(\.\d{1,2})?$/.test(value)) throw new Error('价格需为非负数，最多两位小数。');
    params[param] = Math.round(Number(value) * 100);
  }
  if (params.minPriceFen > params.maxPriceFen) throw new Error('最低价不能高于最高价。');
  if (form.date) params.date = form.date;
  if (form.type) params[category === 'meal' ? 'slot' : 'subtype'] = form.type;
  return params;
}
function summary(category, form) {
  const labels = [];
  if (form.min && form.max) labels.push(form.min + '–' + form.max + ' 元');
  else if (form.min) labels.push(form.min + ' 元起');
  else if (form.max) labels.push('不超过 ' + form.max + ' 元');
  if (form.date) labels.push(dateLabels[category] + ' ' + form.date);
  if (form.type) labels.push(choices(category).find(item=>item.id === form.type).label);
  return labels.join(' · ');
}
function matches(post, params) {
  if (params.minPriceFen != null || params.maxPriceFen != null) {
    if (post.price === '' || post.price == null) return false;
    const fen = Math.round(Number(post.price) * 100);
    if (fen < params.minPriceFen || fen > params.maxPriceFen) return false;
  }
  if (params.slot && !(post.mealSlots || []).includes(params.slot)) return false;
  if (params.subtype && (post.subtype || 'unclassified') !== params.subtype) return false;
  if (!params.date) return true;
  if (params.category === 'meal') return post.day === params.date;
  const stamp = params.category === 'idle' ? post.createdAt : post.expiresAt;
  return Number.isFinite(stamp) && new Date(stamp + 8*3600000).toISOString().slice(0,10) === params.date;
}
module.exports = { choices, dateLabels, emptyFilters, queryFor, summary, matches };
