const java = require('../../java-client');
const { detailPath } = require('../../post-share');
const messages = {
  expired:'登录已过期，请重新登录。',
  password:'密码已更新，请使用新密码登录。'
};
Page({
  data:{method:'wechat',busy:false,canDev:false,error:'',notice:'',signedIn:false},
  onLoad(params = {}) {
    this.source = params.source === 'invite' ? 'invite' : 'direct';
    this.sharedPost = this.source === 'invite' ? detailPath(params.postId) : '';
    this.sharedId = this.sharedPost ? params.postId : '';
    this.setData({canDev:java.usingLocalTestResident(),notice:Object.prototype.hasOwnProperty.call(messages,params.reason) ? messages[params.reason] : '',
      method:params.reason === 'password' ? 'phone' : 'wechat'});
  },
  onShow() {
    if (java.isLoggedIn() && !this.data.busy) return this.enter();
  },
  onUnload() { this.closed=true; java.cancelLogin(this.loginVersion); },
  choose(e) {
    const method = e.currentTarget.dataset.method;
    if (this.data.busy || !['wechat','phone'].includes(method)) return;
    this.setData({method,error:'',notice:''});
  },
  wechat() { return this.authenticate('wechat'); },
  dev() { if (this.data.canDev) return this.authenticate('dev'); },
  phone(e) {
    const {phone,password} = e.detail.value;
    if (!/^1[3-9][0-9]{9}$/.test(phone)) return this.setData({error:'请输入 11 位手机号。'});
    if (!java.validPassword(password)) return this.setData({error:'请输入 8–32 位密码，仅支持英文、数字和符号，不含空格。'});
    return this.authenticate('phone',phone,password);
  },
  async authenticate(method,phone,password) {
    if (this.data.busy || this.closed) return;
    this.setData({busy:true,error:'',notice:''});
    try {
      const pending = method === 'phone' ? java.loginPhone(phone,password)
        : method === 'dev' ? java.loginDev() : java.loginWechat();
      this.loginVersion = java.sessionVersion();
      await pending;
    } catch(err) {
      if (this.closed) return;
      const error = err.code === 'CONFIG' ? err.message :
        err.status === 429 ? '尝试次数较多，请稍后再试。' :
        err.code === 'NETWORK' ? '暂时连不上服务，请检查网络后重试。' :
        err.status >= 500 ? (method === 'phone' ? '手机号登录暂不可用，请稍后重试或使用微信登录。' : '登录服务暂不可用，请稍后重试。') :
        method === 'phone' ? '登录失败，请检查手机号和密码。' :
        method === 'dev' ? '测试登录不可用，请检查本机开发服务。' : '微信登录失败，请重试或改用手机号。';
      this.setData({busy:false,error});
      return;
    }
    if (!this.closed) await this.enter();
  },
  async enter() {
    const version = java.sessionVersion();
    this.setData({signedIn:true,busy:true,error:''});
    try {
      const me = await java.getMe();
      if (this.closed || version !== java.sessionVersion()) return;
      const url = me.status === 'approved'
        ? this.sharedPost || '/pages/board/index?source=' + this.source
        : '/pages/resident/index?source=' + this.source + (this.sharedId ? '&postId=' + this.sharedId : '');
      wx.reLaunch({url,fail:()=>{
        if (!this.closed) this.setData({busy:false,error:'暂时无法打开页面，请重试。'});
      }});
    } catch (_) {
      if (!this.closed && version === java.sessionVersion())
        this.setData({busy:false,error:'暂时无法查询住户资格，请重试。'});
    }
  },
  account() { wx.navigateTo({url:'/pages/account/index'}); }
});
