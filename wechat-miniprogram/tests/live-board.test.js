const test = require('node:test');
const assert = require('node:assert/strict');
const java = require('../miniprogram/java-client');
function view(name, params = {}) {
  let page;
  global.Page = def => { page = { ...def, data:structuredClone(def.data), setData(patch, done){Object.assign(this.data, patch);done?.();} }; };
  const file = require.resolve('../miniprogram/pages/' + name + '/index');
  delete require.cache[file]; require(file); page.onLoad?.(params); return page;
}
function host(t, route) {
  global.wx = {pageScrollTo:()=>{}, getDeviceInfo:()=>({platform:'devtools'}), getAccountInfoSync:()=>({miniProgram:{envVersion:'develop'}})};
  java.reset();
  java.setTransport(async q => {
    if(q.path.endsWith('/dev/sessions')) return {body:{accessToken:'test'}};
    assert.equal(q.header.Authorization,'Bearer test');
    if(q.path.endsWith('/me')) return {body:{status:'approved', allowedActions:['chat.send','drafts.create']}};
    return {body:await route(q)};
  });
  t.after(()=>{java.reset();delete global.wx;delete global.Page;});
}
test('本机普通大厅和历史示例入口读取同一份实时帖子，筛选和我的发布交给后端',async t=>{
  const paths=[];
  host(t,q=>{paths.push(q.path);return {items:[{postId:'p1',category:'idle',title:'书柜',state:'open',displayPriceFen:1250,photos:[],slots:[],createdAt:'2026-12-04T00:00:00Z'}],nextCursor:null};});
  const board=view('board',{sample:'1'});await board.reload();
  assert.equal(board.data.sample,false);assert.equal(board.data.items[0].title,'书柜');assert.equal(board.data.items[0].priceLabel,'¥12.5 / 件');
  board.setData({mine:true,category:'idle'});await board.reload();
  assert.ok(paths.at(-1).includes('mine=true'));assert.ok(paths.at(-1).includes('category=idle'));
});
test('帖子路由未上线时仅大厅和餐食可读取实时菜单；我的发布与无权限响应不混入菜单',async t=>{
  const seen=[];let status=404;
  host(t,q=>{seen.push(q.path);if(q.path.startsWith('/api/v1/posts'))throw Object.assign(Error('帖子请求失败'),{status});if(q.path.startsWith('/api/v1/offers'))return {items:[{offerId:'o1',title:'实时菜名',slots:['dinner'],serviceDate:'2026-12-06',unitPriceFen:2300,remainingQty:4,cutoffAt:'2026-12-06T00:00:00Z'}],nextCursor:null};assert.fail(q.path);});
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
    cutoffAt:'2099-01-03T00:00:00Z',version:2,mine:true,offer:{offerId:'right-offer',slots:['lunch'],remainingQty:1}};
  host(t,q=>{
    calls.push(q.path);
    if (q.path==='/api/v1/posts/meal-post') return dto;
    if (q.path==='/api/v1/posts/meal-post/comments') {
      if(q.method==='POST'){sent=q;return {};}
      return {items:[],nextCursor:null};
    }
    if(q.path==='/api/v1/order-drafts'){draft=q;return {draftId:'d1'};}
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
  const mine=view('board',{tab:'mine'});await mine.reload();assert.equal(mine.data.items[0].id,'meal-post');
});

test('空帖子列表保留为空，正常入口和旧演示链接都不会带入演示聊天',async t=>{
  const calls=[];
  host(t,q=>{calls.push(q.path);return {items:[],nextCursor:null};});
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
  const media=require('../miniprogram/resident-board');
  const ref=await media.stagePhoto('wxfile://preview.jpg','photo-key');assert.equal(ref.photoId,'img-1');
  const src=await media.photo(ref.photoId,'thumbnail');assert.equal(src,'data:image/png;base64,iVA=');
  assert.match(calls.at(-1),/photos\/img-1\?variant=thumbnail$/);
});

test('帖子接口只开放读时，发布页显示服务状态且不会提交或写入模拟器', async t=>{
  const seen=[];
  host(t,q=>{seen.push(q.method);assert.equal(q.path,'/api/v1/posts');return 'GET,HEAD,OPTIONS';});
  const compose=view('compose');await compose.onShow();
  assert.equal(compose.data.publishUnavailable,true);
  compose.setData({title:'柜子',body:'自取'});await compose.submit();
  assert.deepEqual(seen,['OPTIONS']);assert.equal(compose.data.title,'柜子');
});

const tap = dataset => ({currentTarget:{dataset}});
const field = (name, value) => ({currentTarget:{dataset:{field:name}},detail:{value}});
test('三栏各自保存价格日期和类型，翻页、切换和重置沿用正确的请求',async t=>{
  const paths=[];
  host(t,q=>{paths.push(new URL(q.path,'http://local').searchParams);return {items:[],nextCursor:q.path.includes('cursor=')?null:'page2'};});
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
  host(t,q=>{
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
  host(t, q => {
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
  host(t, q => q.method === 'OPTIONS' ? 'GET, POST' : {items:[]});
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
  host(t, request => {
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
  host(t, q=>{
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
  host(t,q=>{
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
  host(t, req=>{calls.push(req.path);return {items:[],nextCursor:null};});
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
