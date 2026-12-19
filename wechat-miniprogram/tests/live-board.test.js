const test = require('node:test');
const assert = require('node:assert/strict');
const java = require('../miniprogram/java-client');
function view(name, params = {}) {
  let page;
  global.Page = def => { page = { ...def, data:structuredClone(def.data), setData(patch, done){Object.assign(this.data, patch);done?.();} }; };
  const file = require.resolve('../miniprogram/pages/' + name + '/index');
  delete require.cache[file]; require(file); page.onLoad?.(params); return page;
}
async function host(t, route) {
  global.wx = {pageScrollTo:()=>{}, getDeviceInfo:()=>({platform:'devtools'}), getAccountInfoSync:()=>({miniProgram:{envVersion:'develop'}})};
  java.reset();
  java.setTransport(async q => {
    if(q.path.endsWith('/dev/sessions')) return {body:{accessToken:'test'}};
    assert.equal(q.header.Authorization,'Bearer test');
    if(q.path.endsWith('/me')) return {body:{status:'approved', allowedActions:['chat.send','drafts.create']}};
    return {body:await route(q)};
  });
  t.after(()=>{java.reset();delete global.wx;delete global.Page;});
  await java.loginDev();
}
test('本机普通大厅和历史示例入口读取同一份实时帖子，筛选和我的发布交给后端',async t=>{
  const paths=[];
  await host(t,q=>{paths.push(q.path);return {items:[{postId:'p1',category:'idle',title:'书柜',state:'open',displayPriceFen:1250,photos:[],slots:[],createdAt:'2026-12-04T00:00:00Z'}],nextCursor:null};});
  const board=view('board',{sample:'1'});await board.reload();
  assert.equal(board.data.sample,false);assert.equal(board.data.items[0].title,'书柜');assert.equal(board.data.items[0].priceLabel,'¥12.5 / 件');
  board.setData({mine:true,category:'idle'});await board.reload();
  assert.ok(paths.at(-1).includes('mine=true'));assert.ok(paths.at(-1).includes('category=idle'));
});
test('帖子路由未上线时仅大厅和餐食可读取实时菜单；我的发布与无权限响应不混入菜单',async t=>{
  const seen=[];let status=404;
  await host(t,q=>{seen.push(q.path);if(q.path.startsWith('/api/v1/posts'))throw Object.assign(Error('帖子请求失败'),{status});if(q.path.startsWith('/api/v1/offers'))return {items:[{offerId:'o1',title:'实时菜名',slots:['dinner'],serviceDate:'2026-12-06',unitPriceFen:2300,remainingQty:4,cutoffAt:'2026-12-06T00:00:00Z'}],nextCursor:null};assert.fail(q.path);});
  const page=view('board');await page.reload();
  assert.equal(page.data.items[0].offerId,'o1');assert.equal(page.data.menuOnly,true);
  for(const patch of [{mine:true},{mine:false,category:'sams'}]){seen.length=0;page.setData(patch);await page.reload();assert.equal(page.data.items.length,0);assert.ok(!seen.some(p=>p.includes('/offers')));}
  status=403;seen.length=0;page.setData({category:''});await page.reload();assert.equal(page.data.items.length,0);assert.ok(!seen.some(p=>p.includes('/offers')));
});

test('实时详情、匿名留言、发帖和我的发布使用同一服务，名称相同的菜品按报价编号建草稿',async t => {
  let sent, published, draft, route;
  const calls=[];
  const dto = {postId:'meal-post',category:'meal',title:'一荤一素',state:'open',body:'交接点门口取餐',
    displayPriceFen:1800,serviceDate:'2099-01-03',slots:['lunch'],photos:[],createdAt:'2026-12-05T00:00:00Z',
    cutoffAt:'2099-01-03T00:00:00Z',version:2,mine:true,offer:{offerId:'right-offer',slots:['lunch'],remainingQty:1,
      unitPriceFen:1800,termsVersion:1,serviceDate:'2099-01-03'}};
  await host(t,q=>{
    calls.push(q.path);
    if (q.path==='/api/v1/posts/meal-post') return dto;
    if (q.path==='/api/v1/posts/meal-post/comments') {
      if(q.method==='POST'){sent=q;return {};}
      return {items:[],nextCursor:null};
    }
    if(q.path==='/api/v1/order-drafts'){draft=q;return {...dto.offer,...q.data,draftId:'d1',totalFen:1800,expiresAt:dto.cutoffAt};}
    if(q.path==='/api/v1/posts' && q.method==='OPTIONS')return 'GET, POST, OPTIONS';
    if(q.path==='/api/v1/posts' && q.method==='POST'){published=q;return dto;}
    if(q.path==='/api/v1/posts?mine=true') return {items:[dto],nextCursor:null};
    assert.fail(q.path);
  });
  wx.navigateTo=wx.redirectTo=({url})=>{route=url;};wx.showToast=()=>{};
  const compose=view('compose');await compose.onShow();
  assert.equal(compose.data.sample,false);assert.equal(compose.data.ready,true);
  compose.setData({title:'一荤一素',body:'交接点门口取餐',category:'meal',price:'18.25',day:'2099-01-03',endDay:'2099-01-03',time:'10:30'});
  await compose.submit();assert.equal(published.data.displayPriceFen,1825);assert.deepEqual(published.data.slots,['lunch']);
  assert.ok(published.header['Idempotency-Key']);assert.equal(route,'/pages/detail/index?id=meal-post');
  const detail=view('detail',{id:'meal-post'});await detail.refresh();
  assert.equal(detail.data.bookSlot,'lunch');assert.equal(detail.data.bookMax,1);
  detail.setData({anonymous:true,building:'三栋',room:'',draft:'几点到？'});await detail.send();
  assert.deepEqual(sent.data,{body:'几点到？',visibility:'anonymous',building:'三栋'});
  await detail.bookManual();assert.equal(draft.data.offerId,'right-offer');assert.equal(draft.data.slot,'lunch');
  assert.equal(route,'/pages/chat/index?handoff=1');
  const mine=view('board',{tab:'mine'});await mine.reload();assert.equal(mine.data.items[0].id,'meal-post');
});

test('空帖子列表保留为空，正常入口和旧演示链接都不会带入演示聊天',async t=>{
  const calls=[];
  await host(t,q=>{calls.push(q.path);return {items:[],nextCursor:null};});
  let url;wx.navigateTo=wx.redirectTo=route=>{url=route.url;};
  const gate=view('gate');await gate.onShow();assert.match(url,/^\/pages\/board\/index\?/);
  const board=view('board',{sample:'1'});await board.reload();board.openHelper();assert.equal(url,'/pages/chat/index');
  assert.equal(board.data.items.length,0);assert.equal(board.data.menuOnly,false);
  const chat=view('chat',{sample:'1'});assert.equal(chat.data.mode,'real');assert.equal(chat.data.canDemo,false);
  const admin=view('admin',{sample:'1'});await admin.onShow();assert.equal(url,'/pages/board/index');
  assert.deepEqual(calls,['/api/v1/posts']);
});

test('照片以住户会话上传，读取时保留真实媒体类型，凭据不出现在展示地址',async t=>{
  const calls=[];
  java.reset();
  global.wx={
    getDeviceInfo:()=>({platform:'devtools'}),getAccountInfoSync:()=>({miniProgram:{envVersion:'develop'}}),
    arrayBufferToBase64: data => Buffer.from(data).toString('base64'),
    uploadFile(q) {
      assert.equal(q.name,'file');assert.equal(q.filePath,'wxfile://preview.jpg');
      assert.equal(q.header.Authorization,'Bearer local');assert.equal(q.header['Content-Type'],undefined);
      assert.equal(q.header['Idempotency-Key'],'photo-key');calls.push(q.url);
      q.success({statusCode:201,data:'{"photoId":"img-1"}'});
    },
    request(q) {
      calls.push(q.url);
      if(q.url.endsWith('/dev/sessions')) return q.success({statusCode:200,data:{accessToken:'local'}});
      assert.equal(q.responseType,'arraybuffer');assert.equal(q.header.Authorization,'Bearer local');
      q.success({statusCode:200,header:{'Content-Type':'image/png'},data:new Uint8Array([137,80]).buffer});
    }
  };
  t.after(()=>{delete global.wx;java.reset();});
  await java.loginDev();
  const media=require('../miniprogram/resident-board');
  const ref=await media.stagePhoto('wxfile://preview.jpg','photo-key');assert.equal(ref.photoId,'img-1');
  const src=await media.photo(ref.photoId,'thumbnail');assert.equal(src,'data:image/png;base64,iVA=');
  assert.match(calls.at(-1),/photos\/img-1\?variant=thumbnail$/);
});

test('帖子接口只开放读时，发布页显示服务状态且不会提交或写入模拟器', async t=>{
  const seen=[];
  await host(t,q=>{seen.push(q.method);assert.equal(q.path,'/api/v1/posts');return 'GET,HEAD,OPTIONS';});
  const compose=view('compose');await compose.onShow();
  assert.equal(compose.data.publishUnavailable,true);
  compose.setData({title:'柜子',body:'自取'});await compose.submit();
  assert.deepEqual(seen,['OPTIONS']);assert.equal(compose.data.title,'柜子');
});

const tap = dataset => ({currentTarget:{dataset}});
const field = (name, value) => ({currentTarget:{dataset:{field:name}},detail:{value}});
test('三栏各自保存价格日期和类型，翻页、切换和重置沿用正确的请求',async t=>{
  const paths=[];
  await host(t,q=>{paths.push(new URL(q.path,'http://local').searchParams);return {items:[],nextCursor:q.path.includes('cursor=')?null:'page2'};});
  const board=view('board');
  for(const [category,type,param] of [['meal','lunch','slot'],['idle','books','subtype'],['sams','unclassified','subtype']]){
    await board.filter(tap({id:category}));board.toggleFilters();
    board.editFilter(field('min','20'));board.editFilter(field('max','0'));
    await board.applyFilters();assert.ok(board.data.filterError);
    board.editFilter(field('min','0'));board.editFilter(field('max','25.50'));
    board.editFilter(field('date','2026-12-07'));board.pickFilterType(tap({id:type}));
    await board.applyFilters();assert.equal(board.data.filterOpen,false);
    for(const request of [paths.at(-1),(await board.more(),paths.at(-1))]){
      assert.equal(request.get('minPriceFen'),'0');assert.equal(request.get('maxPriceFen'),'2550');
      assert.equal(request.get('date'),'2026-12-07');assert.equal(request.get(param),type);
    }
    assert.equal(paths.at(-1).get('cursor'),'page2');
  }
  await board.filter(tap({id:'meal'}));assert.equal(paths.at(-1).get('slot'),'lunch');assert.equal(paths.at(-1).has('subtype'),false);
  await board.clearFilters();assert.deepEqual([...paths.at(-1)],[['category','meal']]);
  await board.filter(tap({id:''}));assert.equal(paths.at(-1).size,0);
});

test('供餐表单从取餐点字典选址，重试复用幂等键，发布普通帖子时可选择细分类型',async t=>{
  let route,fail=true;const writes=[];
  await host(t,q=>{
    if(q.method==='OPTIONS')return 'GET, POST';
    if(q.path.startsWith('/api/v1/form-options/pickup'))return q.path.includes('cursor=')
      ?{items:[{code:'east',label:'东门取餐架'}]}:{items:[{code:'north',label:'北门'}],nextCursor:'n+2'};
    if(q.method==='POST'&&q.path==='/api/v1/posts'){writes.push(q);if(fail){fail=false;throw Error('网络中断');}return {postId:'ok'};}
    assert.fail(q.path);
  });
  wx.redirectTo=opt=>{route=opt.url;};
  const compose=view('compose');await compose.onShow();compose.choose(tap({i:1}));
  compose.setData({title:'试餐',body:'现场取餐',price:'0.05',day:'2099-03-02',endDay:'2099-03-02',time:'10:00',dinner:true});
  await compose.toggleBooking({detail:{value:true}});await compose.submit();assert.equal(writes.length,0);
  assert.deepEqual(compose.data.pickupLabels,['请选择取餐点','北门','东门取餐架']);
  compose.selectPickup({detail:{value:'2'}});compose.setData({stock:'6'});
  await compose.submit();await compose.submit();
  assert.equal(writes.length,2);assert.equal(writes[0].header['Idempotency-Key'],writes[1].header['Idempotency-Key']);
  assert.deepEqual(writes[1].data.offer,{enabled:true,serviceDate:'2099-03-02',slots:['lunch','dinner'],cutoffAt:writes[1].data.cutoffAt,unitPriceFen:5,remainingQty:6,pickupCode:'east'});
  assert.equal(route,'/pages/detail/index?id=ok');
  compose.choose(tap({i:0}));compose.pickSubtype({detail:{value:'4'}});await compose.submit();
  assert.equal(writes.at(-1).data.subtype,'books');assert.equal(writes.at(-1).data.offer,undefined);
});

test('发布长表单定位第一处错误，保留图片和已填项，修正后可原地重试', async t => {
  const writes = [];
  const anchors = [];
  await host(t, q => {
    if (q.method === 'OPTIONS') return 'GET, POST';
    if (q.path === '/api/v1/form-options/pickup') return {items:[{code:'east', label:'东门取餐架'}]};
    assert.equal(q.path, '/api/v1/posts');
    writes.push(q);
    if (writes.length === 1) throw Error('网络中断');
    return {postId:'meal'};
  });
  let route;
  wx.redirectTo = opt => { route = opt.url; };
  wx.pageScrollTo = opt => anchors.push(opt.selector);
  const page = view('compose');
  const edit = (field, value) => page.edit({currentTarget:{dataset:{field}},detail:{value}});
  await page.onShow();
  page.choose(tap({i:1}));
  await page.toggleBooking({detail:{value:true}});
  const photos = Array.from({length:9}, (_, i) => ({key:String(i), path:'/draft/' + i}));
  page.setData({photos, title:'香菇鸡饭', body:'  ', dinner:true, day:'2099-03-02', endDay:'2099-03-02', time:'10:00'});
  page.selectPickup({detail:{value:1}});
  let uploads = 0;
  page.stagePhotos = async chosen => {
    ++uploads;
    assert.deepEqual(chosen, photos);
    return chosen.map(photo => photo.key);
  };

  await page.submit();
  assert.equal(anchors.at(-1), '#compose-body');
  assert.deepEqual(Object.keys(page.data.fieldErrors), ['body','price','stock']);
  assert.match(page.data.fieldErrors.body, /请填写详情/);
  assert.equal(page.data.error, '');
  assert.equal(page.data.pickupCode, 'east');
  assert.equal(page.data.dinner, true);
  assert.deepEqual(page.data.photos, photos);
  edit('body', '东门取餐架取餐');
  assert.equal(page.data.fieldErrors.body, undefined);
  await page.submit();
  assert.equal(anchors.at(-1), '#compose-price');
  edit('price', '18.50');
  edit('stock', '0');
  await page.submit();
  assert.equal(anchors.at(-1), '#compose-stock');
  edit('stock', '6');
  page.selectPickup({detail:{value:0}});
  await page.submit();
  assert.equal(anchors.at(-1), '#compose-pickup');
  assert.match(page.data.fieldErrors.pickup, /选择/);
  assert.equal(uploads, 0);
  assert.equal(writes.length, 0);

  page.selectPickup({detail:{value:1}});
  const lastScroll = anchors.length;
  await page.submit();
  assert.match(page.data.error, /网络/);
  assert.deepEqual(page.data.fieldErrors, {});
  assert.equal(route, undefined);
  assert.equal(page.data.busy, false);
  assert.equal(page.data.title, '香菇鸡饭');
  assert.equal(page.data.stock, '6');
  await page.submit();
  assert.equal(anchors.length, lastScroll);
  assert.equal(route, '/pages/detail/index?id=meal');
  assert.deepEqual(writes[0].data, writes[1].data);
  assert.equal(writes[0].header['Idempotency-Key'], writes[1].header['Idempotency-Key']);
});

test('发布字段错误按栏目和已显示控件定位', async t => {
  await host(t, q => q.method === 'OPTIONS' ? 'GET, POST' : {items:[]});
  const anchors = [];
  wx.pageScrollTo = opt => anchors.push(opt.selector);
  const page = view('compose');
  await page.onShow();
  page.choose(tap({i:1}));
  page.chooseMeal(tap({value:'lunch'}));
  await page.submit();
  assert.equal(anchors.at(-1), '#compose-title');
  assert.deepEqual(Object.keys(page.data.fieldErrors), ['title','body','slots','day','endDay','time']);
  page.setData({title:'拼单', body:'一起取货'});
  page.choose(tap({i:2}));
  await page.submit();
  assert.equal(anchors.at(-1), '#compose-endDay');
  assert.deepEqual(Object.keys(page.data.fieldErrors), ['endDay','time']);
  page.choose(tap({i:0}));
  assert.deepEqual(page.data.fieldErrors, {});
  assert.equal(page.data.body, '一起取货');
});

test('取餐点在填写期间被停用，保留发餐内容、重读字典并要求重新选址', async t => {
  let point = null;
  const writes = [];
  await host(t, request => {
    if (request.method === 'OPTIONS') return 'GET, POST';
    if (request.path === '/api/v1/form-options/pickup') return {items:point ? [point] : []};
    if (request.method === 'POST' && request.path === '/api/v1/posts') {
      writes.push(request);
      if (request.data.offer.pickupCode !== point.code) {
        throw Object.assign(Error('该取餐点已停用或不可用，请重新选择。'), {status:422,code:'PICKUP_UNAVAILABLE'});
      }
      return {postId:'meal'};
    }
    assert.fail(request.path);
  });
  wx.redirectTo = () => {};
  const compose = view('compose');
  await compose.onShow();
  compose.choose(tap({i:1}));
  compose.setData({title:'素菜饭', body:'餐盒自取', price:'12.05', stock:'7', day:'2099-01-01', endDay:'2099-01-01', time:'10:00'});
  await compose.toggleBooking({detail:{value:true}});
  await compose.submit();
  assert.equal(writes.length, 0);
  point = {code:'north',label:'北门'};
  await compose.loadPickup();
  compose.selectPickup({detail:{value:1}});
  point = {code:'west',label:'西门'};
  await compose.submit();
  assert.match(compose.data.fieldErrors.pickup,/重新选择/);
  assert.equal(compose.data.pickupCode, '');
  assert.deepEqual(compose.data.pickupLabels,['请选择取餐点','西门']);
  await compose.submit();
  assert.equal(writes.length, 1);
  compose.selectPickup({detail:{value:1}});
  compose.setData({price:'12.051'});
  await compose.submit();
  assert.match(compose.data.fieldErrors.price,/两位小数/);
  compose.setData({price:'12.05',stock:'1.5'});
  await compose.submit();
  assert.match(compose.data.fieldErrors.stock,/整数/);
  compose.setData({stock:'7'});
  await compose.submit();
  assert.equal(writes.length, 2);
  assert.notEqual(writes[0].header['Idempotency-Key'],writes[1].header['Idempotency-Key']);
  assert.equal(writes[1].data.offer.pickupCode, 'west');
  assert.equal(writes[1].data.offer.unitPriceFen, 1205);
  assert.equal(writes[1].data.displayPriceFen, 1205);
  assert.equal(writes[1].data.offer.remainingQty, 7);
  assert.equal(writes[1].data.title, '素菜饭');
});

test('价格区间包含端点，面议与零元分开，三个日期使用各自栏目含义',()=>{
  const f=require('../miniprogram/post-filters');
  const stamp=Date.parse('2026-12-05T17:00Z');
  const date='2026-12-06';
  assert.ok(f.matches({price:'0',createdAt:stamp},{category:'idle',minPriceFen:0,maxPriceFen:0,date,subtype:'unclassified'}));
  assert.ok(!f.matches({price:'',createdAt:stamp},{category:'idle',minPriceFen:0,date}));
  assert.ok(f.matches({price:'10.01',mealSlots:['dinner','lunch'],day:date},{category:'meal',date,slot:'dinner',minPriceFen:1001,maxPriceFen:1001}));
  assert.ok(f.matches({expiresAt:stamp,subtype:'food'},{category:'sams',date,subtype:'food'}));
  assert.ok(!f.matches({createdAt:stamp,expiresAt:stamp-86400000},{category:'sams',date}));
});

test('筛选异步返回时只展示当前栏目的结果',async t=>{
  let release;
  await host(t, q=>{
    if(q.path.includes('category=idle'))return new Promise(done=>{release=()=>done({items:[{postId:'old',category:'idle',title:'旧结果',state:'open'}]});});
    return {items:[{postId:'now',category:'sams',title:'本栏结果',state:'open'}]};
  });
  const board=view('board');
  const old=board.filter(tap({id:'idle'}));await new Promise(done=>setImmediate(done));
  await board.filter(tap({id:'sams'}));release();await old;
  assert.deepEqual(board.data.items.map(item=>item.id),['now']);
});

test('已发餐帖开订复用原供应安排，保留微秒级截单时间，其他住户不能开订',async t=>{
  const cutoff='2099-12-01T10:00:11.123456+08:00';
  let mine=true,request;
  await host(t,q=>{
    if(q.path==='/api/v1/posts/existing')return {mine,state:'open',title:'午晚餐',category:'meal',serviceDate:'2099-12-01',cutoffAt:cutoff,slots:['lunch','dinner'],displayPriceFen:1000};
    if(q.path.endsWith('/pickup'))return {items:[{code:'yard',label:'中庭'}]};
    if(q.path.endsWith('/offer')){request=q;return {offerId:'opened'};}
    assert.fail(q.path);
  });
  wx.redirectTo=()=>{};
  const own=view('compose',{offerFor:'existing'});await own.onShow();assert.ok(own.data.ready);
  own.selectPickup({detail:{value:1}});own.setData({stock:'3'});await own.submit();
  assert.equal(request.data.cutoffAt,cutoff);assert.equal(request.data.remainingQty,3);assert.equal(request.data.pickupCode,'yard');assert.ok(request.header['Idempotency-Key']);
  mine=false;const other=view('compose',{offerFor:'existing'});await other.onShow();assert.equal(other.data.ready,false);
});

test('筛选弹层在应用前保留原列表，取消丢弃草稿，重置只影响当前栏目', async t => {
  const calls=[];
  await host(t, req=>{calls.push(req.path);return {items:[],nextCursor:null};});
  const board=view('board');
  await board.filter(tap({id:'meal'}));
  board.toggleFilters();
  board.pickFilterType(tap({id:'dinner'}));
  await board.applyFilters();
  const count=calls.length;
  board.toggleFilters();
  board.resetFilterDraft();
  assert.equal(board.data.filterOpen,true);
  assert.equal(board.data.filterSummary,'晚餐');
  assert.equal(board.data.form.type,'');
  board.pickFilterDate(tap({value:board.data.quickDates[1].value}));
  board.closeFilters();
  board.toggleFilters();
  assert.equal(board.data.form.type,'dinner');
  assert.equal(board.data.form.date,'');
  assert.equal(calls.length,count);
  board.resetFilterDraft();
  await board.applyFilters();
  assert.equal(board.data.filterOpen,false);
  assert.equal(board.data.filterSummary,'');
  assert.equal(calls.length,count+1);
  assert.equal(calls.at(-1),'/api/v1/posts?category=meal');
});

function pageEvents(t) {
  const calls = [];
  t.mock.method(require('../miniprogram/client-events'), 'track', (...args) => { calls.push(args); });
  return calls;
}

test('大厅只统计成功进入，重复展示回调、筛选、翻页与刷新共用一次浏览', async t => {
  const calls = pageEvents(t);
  await host(t, q => ({
    items: [], nextCursor:q.path.includes('cursor=') ? null : 'next'
  }));
  wx.pageScrollTo = () => {};
  const hall = view('board');
  await hall.onShow();
  await hall.onShow();
  await hall.selectCategory('idle');
  await hall.more();
  await hall.reload();
  assert.deepEqual(calls, [['board_view']]);

  await hall.section({currentTarget:{dataset:{tab:'mine'}}});
  await hall.onShow();
  assert.equal(calls.length, 1);
  await hall.section({currentTarget:{dataset:{tab:'home'}}});
  hall.onHide();
  await hall.onShow();
  assert.deepEqual(calls, [['board_view'], ['board_view'], ['board_view']]);
});

test('未获批大厅、示例和隐藏后的迟到响应都不记录大厅浏览', async t => {
  const calls = pageEvents(t);
  await host(t, () => ({ items:[], nextCursor:null }));
  const board = require('../miniprogram/resident-board');
  let resolve, release;
  const started = new Promise(done => { resolve = done; });
  t.mock.method(board, 'feed', () => new Promise(done => { release = done; resolve(); }));
  const hall = view('board');
  const opening = hall.onShow();
  await started;
  hall.onHide();
  release({items:[], next:''});
  await opening;

  wx.reLaunch = () => {};
  t.mock.method(java, 'getMe', async () => ({ status:'pending', allowedActions:[] }));
  await hall.onShow();
  const config = require('../miniprogram/config');
  const offline = config.offlineDemo;
  t.after(() => { config.offlineDemo = offline; });
  config.offlineDemo = true;
  const sample = view('board', {sample:'1'});
  assert.equal(sample.data.sample, true);
  await sample.onShow();
  assert.deepEqual(calls, []);
});

test('帖子实际显示后才记录其编号，分页、刷新不重计，重新进入算新浏览', async t => {
  const calls = pageEvents(t);
  const id = '10000000-1111-4000-8000-000000000001';
  let visible = false;
  await host(t, q => {
    if (q.path.includes('/comments')) return {items:[], nextCursor:null};
    assert.equal(q.path, '/api/v1/posts/' + id);
    if (!visible) throw Object.assign(Error('帖子不可用'), {status:404});
    return {postId:id, category:'idle', state:'open', title:'图书', photos:[], slots:[]};
  });
  const detail = view('detail', {id});
  await detail.onShow();
  assert.deepEqual(calls, []);
  visible = true;
  await detail.refresh();
  await detail.load(true);
  await detail.onShow();
  detail.onHide();
  await detail.onShow();
  assert.deepEqual(calls, [['post_view', id], ['post_view', id]]);
});

test('客服只统计可用的真实会话入口，手动确认、拒绝访问和隐藏时的回包均不计', async t => {
  const calls = pageEvents(t);
  await host(t, () => { throw Error('意外请求'); });
  let actions = [], hold = false, release;
  t.mock.method(java, 'getMe', () => hold ? new Promise(done => { release = done; })
    : Promise.resolve({status:'approved', allowedActions:actions}));
  const chat = view('chat');
  await chat.onShow();
  assert.deepEqual(calls, []);
  actions = ['chat.send'];
  hold = true;
  const opening = chat.refreshAccess();
  chat.onHide();
  release({status:'approved', allowedActions:actions});
  await opening;
  assert.deepEqual(calls, []);

  hold = false;
  await chat.onShow();
  await chat.onShow();
  await chat.refreshAccess();
  chat.onHide();
  await chat.onShow();
  const manualConfirm = view('chat', {handoff:'1'});
  await manualConfirm.onShow();
  wx.redirectTo = () => {};
  const myOrders = view('chat', {view:'orders'});
  await myOrders.onShow();
  assert.deepEqual(calls, [['agent_open'], ['agent_open']]);
});

test('详情翻页断网保留正文和留言，原游标重试，撤销资格后清除内容', async t => {
  let fail = 503;
  const calls = [];
  await host(t, q => {
    if (q.path === '/api/v1/posts/meal') return {postId:'meal',title:'香菇鸡饭',category:'meal',state:'open',slots:['lunch'],photos:[],
      offer:{offerId:'offer',slots:['lunch'],remainingQty:3,unitPriceFen:1685}};
    if (q.path.startsWith('/api/v1/posts/meal/comments')) {
      calls.push(q.path);
      if (q.path.includes('cursor=') && fail) throw Object.assign(Error('请求失败'),{status:fail});
      const id = q.path.includes('cursor=') ? '2' : '1';
      return {items:[{commentId:id,body:'留言'+id}], nextCursor:'next'};
    }
    assert.fail(q.path);
  });
  const detail = view('detail',{id:'meal'});
  await detail.onShow();
  detail.changeQty(tap({delta:1}));
  assert.equal(detail.data.bookTotal, '33.70 元');
  await detail.more();
  assert.equal(detail.data.post.title, '香菇鸡饭');
  assert.equal(detail.data.items.length, 1);
  assert.equal(detail.data.next, 'next');
  assert.match(detail.data.moreError, /请求失败/);
  fail = 0;
  await detail.more();
  assert.deepEqual(detail.data.items.map(c=>c.id), ['1','2']);
  assert.equal(calls.at(-1), calls.at(-2));
  fail = 403;
  await detail.more();
  assert.equal(detail.data.post, null);
  assert.deepEqual(detail.data.items, []);
});

test('留言断网在输入处重试，匿名、住址和幂等键保留', async t => {
  const writes = [];
  await host(t, q => {
    if(q.path === '/api/v1/posts/p') return {postId:'p',category:'idle',state:'open',title:'闲置书',photos:[]};
    if(q.path.endsWith('/comments') && q.method==='POST') {
      writes.push(q);
      if(writes.length===1) throw Object.assign(Error('网络中断'),{code:'NETWORK'});
      return {};
    }
    return {items:[]};
  });
  wx.showToast=()=>{};
  const detail=view('detail',{id:'p'});
  await detail.onShow();
  detail.setData({draft:' 想看看 ',building:'3栋',room:'501',anonymous:true});
  await detail.send();
  assert.match(detail.data.commentError,/网络中断/);
  assert.equal(detail.data.draft,' 想看看 ');
  assert.equal(detail.data.room,'501');
  await detail.send();
  assert.equal(detail.data.commentError,'');
  assert.equal(detail.data.draft,'');
  assert.deepEqual(writes[0].data,writes[1].data);
  assert.equal(writes[0].header['Idempotency-Key'], writes[1].header['Idempotency-Key']);
});

test('大厅继续翻页使用原游标，拒绝访问时收起旧帖子和导航', async t=>{
  let failure=503;
  const cursors=[];
  await host(t,q=>{
    cursors.push(q.path);
    if(q.path.includes('cursor=') && failure) throw Object.assign(Error('读取失败'),{status:failure});
    return {items:[{postId:'first',state:'open',category:'idle',title:'书架',photos:[]}],nextCursor:q.path.includes('cursor=')?'page-three':'page-two'};
  });
  const board=view('board');
  await board.onShow();
  await board.more();
  assert.equal(board.data.items.length,1);
  assert.equal(board.data.next,'page-two');
  failure=0; await board.more();
  assert.equal(cursors.at(-1),cursors.at(-2));
  failure=403; await board.more();
  assert.equal(board.data.items.length,0);
  assert.equal(board.data.admitted,false);
  assert.equal(board.data.next,'');
});

test('审核确认期间连点只出现一次确认，取消后可以再次审核', async t=>{
  await host(t,q=>assert.fail(q.path));
  let modalCount=0, respond;
  wx.showModal=opt=>{modalCount++;respond=opt.success;};
  const admin=view('admin');
  const event=tap({id:'p',name:'测试住户',status:'approved'});
  const first=admin.review(event);
  const second=admin.review(event);
  assert.equal(modalCount,1);
  respond({confirm:false});
  await Promise.all([first,second]);
  assert.equal(admin.data.saving,false);
  const again=admin.review(event);
  assert.equal(modalCount,2);
  respond({confirm:false});await again;
});

test('大厅、餐帖随 Java 的客服与预订开关更新，规则入口直接问社区规则',async t=>{
  let actions=['chat.send','drafts.create'];
  const routes=[];
  await host(t,q=>{
    if(q.path==='/api/v1/posts/meal')return {postId:'meal',title:'午餐',state:'open',category:'meal',offer:{offerId:'o',slots:['lunch'],remainingQty:3,unitPriceFen:1800}};
    if(q.method==='GET') return {items:[]};
    assert.fail(q.path);
  });
  t.mock.method(java,'getMe',async()=>({status:'approved',allowedActions:actions}));
  wx.navigateTo=opt=>routes.push(opt.url);
  const hall=view('board');
  const detail=view('detail',{id:'meal'});
  await hall.onShow(); await detail.onShow();
  assert.equal(hall.data.canChat,true);
  hall.openRules();
  assert.deepEqual(routes,['/pages/chat/index?topic=rules']);
  assert.equal(detail.data.canBook,true);
  actions=[];
  await hall.onShow(); await detail.onShow();
  assert.equal(hall.data.canChat,false);
  assert.equal(detail.data.canChat,false);
  assert.equal(detail.data.canBook,false);
  hall.openRules();hall.openHelper();detail.askMeal();await detail.bookManual();
  assert.equal(routes.length,1);
});

test('餐帖资格查询断网可保留公开正文，刷新后按权限恢复预订', async t => {
  await host(t,q=>{
    if(q.path==='/api/v1/posts/m')return {postId:'m',title:'午餐',state:'open',category:'meal',offer:{offerId:'o',slots:['lunch'],remainingQty:3,unitPriceFen:1800}};
    if(q.path.includes('/comments'))return {items:[]};
    assert.fail(q.path);
  });
  let online=false;
  t.mock.method(java,'getMe',async()=>{
    if(!online) throw Object.assign(Error('网络中断'),{code:'NETWORK'});
    return {status:'approved',allowedActions:['drafts.create']};
  });
  const detail=view('detail',{id:'m'});
  await detail.onShow();
  assert.equal(detail.data.post.title,'午餐');
  assert.match(detail.data.serviceError,/刷新/);
  assert.equal(detail.data.canBook,false);
  online=true;
  await detail.refresh();
  assert.equal(detail.data.serviceError,'');
  assert.equal(detail.data.canBook,true);
  assert.equal(detail.data.canChat,false);
});

test('多图上传中返回，已在途的首张完成后不再上传、不发布、不跳转', async t=>{
  const writes=[];
  let release;
  await host(t,q=>{
    if(q.method==='OPTIONS')return 'GET, POST, OPTIONS';
    writes.push(q.path);
    if(writes.length===1)return new Promise(done=>{release=done;});
    return {photoId:'p2',postId:'stale'};
  });
  const routes=[];
  wx.redirectTo=({url})=>routes.push(url);
  const page=view('compose');
  await page.onShow();
  page.setData({title:'绘本',body:'周末自取',photos:[{key:'a',path:'a.jpg'},{key:'b',path:'b.jpg'}]});
  const pending=page.submit();
  await new Promise(done=>setImmediate(done));
  page.onUnload();
  release({photoId:'p1'});
  await pending;
  assert.deepEqual(writes,['/api/v1/photos']);
  assert.deepEqual(routes,[]);
});

test('多图弱网重试保留成功图片、封面顺序和请求键，发帖回包迟到不再跳转', async t=>{
  const images=[],posts=[],routes=[];
  let release;
  await host(t,q=>{
    if(q.method==='OPTIONS')return 'GET, POST, OPTIONS';
    if(q.path==='/api/v1/photos') {
      images.push([q.filePath,q.header['Idempotency-Key']]);
      if(images.length===2)throw Object.assign(Error('断网'),{status:503});
      return {photoId:'id-'+q.filePath};
    }
    posts.push(q);
    return new Promise(done=>{release=done;});
  });
  wx.redirectTo=({url})=>routes.push(url);
  const page=view('compose');
  await page.onShow();
  page.setData({title:'绘本',body:'自取',photos:[{key:'a',path:'a.jpg'},{key:'b',path:'b.jpg'}]});
  page.setCover(tap({key:'b'}));
  await page.submit();
  assert.ok(page.data.error);
  assert.equal(posts.length,0);
  const pending=page.submit();
  await page.submit();
  await new Promise(done=>setImmediate(done));
  assert.deepEqual(images.map(x=>x[0]),['b.jpg','a.jpg','a.jpg']);
  assert.equal(images[1][1],images[2][1]);
  assert.equal(posts.length,1);
  assert.deepEqual(posts[0].data.photoIds,['id-b.jpg','id-a.jpg']);
  page.onUnload();
  release({postId:'posted'});
  await pending;
  assert.deepEqual(routes,[]);
});

test('匿名留言断网保留正文与选填住址，重试防连点并沿用原键，成功清空输入',async t=>{
  const writes=[];
  await host(t,q=>{
    if(q.path==='/api/v1/posts/book')return {postId:'book',category:'idle',state:'open',title:'绘本',photos:[]};
    if(q.method==='GET')return {items:[]};
    writes.push(q);
    if(writes.length===1)throw Object.assign(Error('断网'),{status:503});
    return {};
  });
  wx.showToast=()=>{};
  const page=view('detail',{id:'book'});
  await page.refresh();
  page.setData({draft:'周六可以吗？',building:'三栋',room:'602',anonymous:true});
  await page.send();
  assert.ok(page.data.commentError);
  assert.equal(page.data.room,'602');
  await Promise.all([page.send(),page.send()]);
  assert.equal(writes.length,2);
  assert.equal(writes[0].header['Idempotency-Key'],writes[1].header['Idempotency-Key']);
  assert.deepEqual(writes[1].data,{visibility:'anonymous',building:'三栋',room:'602',body:'周六可以吗？'});
  assert.deepEqual([page.data.draft,page.data.building,page.data.room],['','','']);
});
