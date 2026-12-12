const java = require('../../java-client');
const labels = {wechat:'微信登录',phone:'手机号登录',dev:'开发工具测试住户'};
const statuses = {approved:'已审核',new:'尚未入区',rejected:'未通过审核',pending:'等待审核',revoked:'资格已撤销'};
Page({
  data:{busy:false,editing:false,identity:'',maskedPhone:'',nickname:'',status:'',statusLabel:'',error:'',canChange:false},
  async onShow() {
    if (this.data.busy) return;
    const account = java.identity();
    if (!account) return java.showLogin();
    const version = java.sessionVersion();
    this.setData({identity:labels[account.method],maskedPhone:account.maskedPhone,canChange:account.method==='phone',
      nickname:'',status:'',statusLabel:'正在查询资格…',error:''});
    try {
      const me = await java.getMe();
      if (!this.closed && version===java.sessionVersion())
        this.setData({nickname:me.nickname||'',status:me.status,statusLabel:statuses[me.status]||'资格待确认'});
    } catch (_) {
      if (!this.closed && version===java.sessionVersion()) this.setData({statusLabel:'暂时无法查询资格'});
    }
  },
  onHide() { this.setData({editing:false,error:''}); },
  onUnload() { this.closed=true; },
  toggle() {
    if (!this.data.busy && this.data.canChange) this.setData({editing:!this.data.editing,error:''});
  },
  async change(e) {
    if (!this.data.canChange || this.data.busy) return;
    const {currentPassword,newPassword,confirmPassword} = e.detail.value;
    if (!java.validPassword(currentPassword)) return this.setData({error:'请检查原密码格式。'});
    if (!java.validPassword(newPassword)) return this.setData({error:'新密码须为 8–32 位英文、数字或符号，不能含空格。'});
    if (currentPassword===newPassword) return this.setData({error:'新密码不能与原密码相同。'});
    if (newPassword!==confirmPassword) return this.setData({error:'两次输入的新密码不一致。'});
    this.setData({busy:true,error:''});
    try {
      await java.changePassword(currentPassword,newPassword);
      this.leave('password');
    } catch(err) {
      if (this.closed || err.code==='SESSION') return;
      const error = err.code==='NETWORK' ? '暂时无法确认结果，请检查网络后重新登录。'
        : err.status===429 ? '尝试次数较多，请稍后再试。'
        : err.code==='CURRENT_PASSWORD_INVALID' ? '原密码不正确，请重新输入。'
        : '密码修改失败，请稍后重试。';
      this.setData({busy:false,error});
    }
  },
  async logout() {
    if (this.data.busy) return;
    this.setData({busy:true,editing:false,error:''});
    const pending = java.logout();
    const version = java.sessionVersion();
    this.leave();
    try { await pending; } catch (_) {
      if (version===java.sessionVersion() && wx.showToast)
        wx.showToast({title:'本机已退出，服务器注销未确认',icon:'none'});
    }
  },
  leave(reason) {
    if (!this.closed) this.setData({nickname:'',maskedPhone:'',status:'',identity:'',statusLabel:'',editing:false,canChange:false});
    java.showLogin(reason);
  }
});
