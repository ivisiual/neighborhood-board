const test = require('node:test');
const assert = require('node:assert/strict');
const java = require('../miniprogram/java-client');
const chat = require('../miniprogram/chat-model');
const events = require('../miniprogram/client-events');
const phone = '138' + '0'.repeat(8);
const password = 'Abcd' + '1'.repeat(4);
function setup(t, transport) {
  const routes=[], calls=[], disk=new Map();
  const navigate = ({url}) => routes.push(url);
  global.wx = {getDeviceInfo:()=>({platform:'devtools'}), getAccountInfoSync:()=>({miniProgram:{envVersion:'develop'}}),
    reLaunch:navigate, redirectTo:navigate, navigateTo:navigate, login(opt){calls.push('wx.login');opt.success({code:'temp'});},
    setStorageSync:(k,v)=>disk.set(k,structuredClone(v)), getStorageSync:k=>disk.get(k),removeStorageSync:k=>disk.delete(k)};
  java.reset();
  java.setTransport(async req=>{calls.push(req.path);return transport(req);});
  t.after(()=>{java.reset();delete global.wx;delete global.Page;});
  return {routes,calls,disk};
}
function page(name,params={}) {
  let view;
  global.Page=def=>{view={...def,data:structuredClone(def.data),setData(o){Object.assign(this.data,o);}}};
  const path=require.resolve('../miniprogram/pages/'+name+'/index');
  delete require.cache[path];require(path);
  view.onLoad?.(params);
  return view;
}
test('冷启动、分享、直接访问和事件回放均不换码或取得开发身份',async t=>{
  const {routes,calls}=setup(t,()=>assert.fail('禁止隐式登录'));
  const gate=page('gate',{source:'invite'}); await gate.onShow();
  assert.equal(routes.at(-1),'/pages/login/index?source=invite');
  await page('login',{source:'invite'}).onShow();
  await page('resident',{preview:'1'}).onShow();
  await page('detail',{id:'post'}).onShow();
  await events.track('board_view');
  await assert.rejects(java.getMe(),{code:'SESSION'});
  assert.deepEqual(calls,[]);
  assert.match(routes.at(-1),/pages\/login/);
});
test('手机号只发到认证接口，账号页仅有掩码，成功改密后需重新登录',async t=>{
  const {calls,disk}=setup(t,q=>{
    if(q.path.endsWith('/phone')){
      assert.deepEqual(q.data,{phone,password,communityCode:'D001'});
      return {body:{accessToken:'secret-token'}};
    }
    assert.equal(q.header.Authorization,'Bearer secret-token');
    if(q.path.endsWith('/me')) return {body:{status:'pending',nickname:'小雨'}};
    assert.equal(q.path,'/api/v1/auth/password');
    assert.deepEqual(q.data,{currentPassword:password,newPassword:password+'!'});
    return {status:204};
  });
  await java.loginPhone(phone,password);
  const account=page('account');await account.onShow();
  assert.equal(account.data.maskedPhone,'138****0000');
  assert.equal(account.data.status,'pending');
  for(const value of [password,phone,'secret-token']) assert.ok(!JSON.stringify(account.data).includes(value));
  for(const bad of ['abc',password,'abcd abcd','密码123456','a'.repeat(33),'1234567\n'])
    await assert.rejects(java.changePassword(password,bad));
  await java.changePassword(password,password+'!');
  await assert.rejects(java.getMe(),{code:'SESSION'});
  assert.deepEqual(calls,['/api/v1/auth/phone','/api/v1/me','/api/v1/auth/password']);
  assert.equal(java.isLoggedIn(),false);
  assert.ok(!JSON.stringify([...disk]).includes(password));
});
test('退出即销毁预订交接、缓存、在途读和旧事件，换号后不接收旧回包',async t=>{
  let actor='a',release;
  const {disk}=setup(t,q=>{
    if(q.path.endsWith('/wechat'))return {body:{accessToken:actor}};
    if(q.path.endsWith('/logout')) {assert.equal(q.header.Authorization,'Bearer a');return {status:204};}
    if(q.path.endsWith('/me'))return {body:{status:'approved',memberId:actor,communityId:'c'}};
    if(q.path.endsWith('/events/batch'))throw Error('offline');
    return new Promise(resolve=>{release=resolve;});
  });
  await java.loginWechat();
  await assert.rejects(java.changePassword(password,password+'!'));
  await events.track('board_view');
  chat.stage({mode:'real',draft:{draftId:'a'}});
  const old=java.listOrders();
  await new Promise(r=>setImmediate(r));
  await java.logout();
  assert.ok(!chat.consume());
  assert.equal(disk.get('neighborhood.client-events.v1')?.length||0,0);
  actor='b'; await java.loginWechat();
  release({body:{items:[{orderId:'private'}]}});
  await assert.rejects(old,{code:'SESSION'});
  assert.equal((await java.getMe()).memberId,'b');
});

test('邀请登录时保留来源，待审和撤权住户都可以退出，断网仍清除本机身份', async t=>{
  let status='pending';
  const {routes,calls}=setup(t,q=>{
    if(q.path.endsWith('/wechat')) return {body:{accessToken:'wx'}};
    assert.equal(q.header.Authorization,'Bearer wx');
    if(q.path.endsWith('/me')) return {body:{status}};
    assert.equal(q.path,'/api/v1/auth/logout');
    throw Object.assign(Error('断网'),{code:'NETWORK'});
  });
  for (status of ['pending','revoked']) {
    const login=page('login',{source:'invite'});
    await login.wechat();
    assert.equal(routes.at(-1),'/pages/resident/index?source=invite');
    const resident=page('resident');
    await resident.onShow();
    resident.openAccount();
    assert.equal(routes.at(-1),'/pages/account/index');
    const account=page('account');
    await account.onShow();
    assert.equal(account.data.status,status);
    assert.equal(account.data.canChange,false);
    await account.logout();
    assert.match(routes.at(-1),/^\/pages\/login\/index/);
    assert.equal(java.isLoggedIn(),false);
    assert.equal(account.data.identity,'');
  }
  assert.equal(calls.filter(c=>c==='wx.login').length,2);
});
test('登录错误不回显服务端凭据，改密失败可重试，新密码确认一致后清空登录',async t=>{
  let wrong=true;
  const {routes,calls}=setup(t,q=>{
    if(wrong) throw Object.assign(Error('敏感信息'+password),{status:400});
    if(q.path.endsWith('/phone')) return {body:{accessToken:'secret'}};
    if(q.path.endsWith('/me'))return {body:{status:'approved'}};
    assert.equal(q.path,'/api/v1/auth/password');
    return {status:204};
  });
  const login=page('login');
  login.choose({currentTarget:{dataset:{method:'phone'}}});
  const submit=value=>({detail:{value}});
  await login.phone(submit({phone,password}));
  assert.doesNotMatch(login.data.error,/敏感信息/);
  assert.equal(login.data.busy,false);
  wrong=false;
  await login.phone(submit({phone,password}));
  assert.equal(routes.at(-1),'/pages/board/index?source=direct');
  const account=page('account');await account.onShow();account.toggle();
  const form={currentPassword:password,newPassword:password+'!',confirmPassword:'bad'};
  await account.change(submit(form));
  assert.match(account.data.error,/不一致/);
  form.confirmPassword=form.newPassword;
  wrong=true;await account.change(submit(form));
  assert.equal(java.isLoggedIn(),true);
  assert.equal(account.data.busy,false);
  assert.doesNotMatch(account.data.error,/敏感信息/);
  wrong=false;await account.change(submit(form));
  assert.match(routes.at(-1),/reason=password/);
  assert.equal(java.isLoggedIn(),false);
  assert.equal(calls.filter(c=>c.endsWith('/password')).length,2);
});
test('旧的认证回执和事件收据都不能恢复上一个账号',async t=>{
  let resolveLogin,resolveReceipt;
  const {disk}=setup(t,q=>{
    if(q.path.endsWith('/phone'))return new Promise(r=>{resolveLogin=r;});
    if(q.path.endsWith('/wechat'))return {body:{accessToken:'ok'}};
    if(q.path.endsWith('/me'))return {body:{status:'approved',communityId:'C',memberId:'B'}};
    if(q.path.endsWith('/events/batch'))return new Promise(r=>{resolveReceipt=r;});
    assert.equal(q.path,'/api/v1/auth/logout');
    return {status:204};
  });
  const login=java.loginPhone(phone,password);
  await java.logout();
  await java.loginWechat();
  resolveLogin({body:{accessToken:'late'}});
  await assert.rejects(login,{code:'SESSION'});
  assert.equal(java.identity().method,'wechat');
  const visit=events.track('board_view');
  await new Promise(r=>setImmediate(r));
  await java.logout();
  resolveReceipt({body:{accepted:1,duplicates:0}});
  await visit;
  assert.equal(disk.has('neighborhood.client-events.v1'),false);
});
test('登录页面关闭后，延迟到达的微信换码结果自动失效', async t=>{
  let finish;
  const {routes}=setup(t,q=>new Promise(done=>{finish=done;}));
  const login=page('login');
  const pending=login.wechat();
  await new Promise(r=>setImmediate(r));
  login.onUnload();
  finish({body:{accessToken:'delayed'}});
  await pending;
  assert.equal(java.isLoggedIn(),false);
  assert.deepEqual(routes,[]);
});

test('手机号会话 401 后仅回登录页，重试不会静默切换微信或开发身份',async t=>{
  const {calls,routes}=setup(t,q=>{
    if(q.path.endsWith('/phone')) return {body:{accessToken:'first'}};
    throw Object.assign(Error('过期'),{status:401});
  });
  await java.loginPhone(phone,password);
  await assert.rejects(java.getMe(),{status:401});
  assert.match(routes.at(-1),/pages\/login\/index.*expired/);
  await assert.rejects(java.listOrders(),{code:'SESSION'});
  assert.equal(java.identity(),null);
  assert.deepEqual(calls,['/api/v1/auth/phone','/api/v1/me']);
});

test('服务不可用、原密码错误和限频分别提示，失败不回显请求内容',async t=>{
  let error={status:503};
  setup(t,q=>{
    if(error) throw Object.assign(Error(password),error);
    if(q.path.endsWith('/phone')) return {body:{accessToken:'fixture'}};
    if(q.path.endsWith('/me')) return {body:{status:'approved'}};
    throw new Error(q.path);
  });
  const login=page('login');
  const input={detail:{value:{phone,password}}};
  await login.phone(input);
  assert.match(login.data.error,/暂不可用.*微信/);
  assert.ok(!login.data.error.includes(password));
  error=null;
  await login.phone(input);
  const account=page('account');
  await account.onShow();
  account.toggle();
  const value={currentPassword:password,newPassword:password+'!',confirmPassword:password+'!'};
  for(const [failure,expected] of [[{status:422,code:'CURRENT_PASSWORD_INVALID'},/原密码不正确/],[{status:429},/稍后再试/]]){
    error=failure;
    await account.change({detail:{value}});
    assert.match(account.data.error,expected);
    assert.ok(!account.data.error.includes(password));
    assert.ok(java.isLoggedIn());
  }
});
