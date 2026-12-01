const { env } = require('./config');
App({
  onLaunch() {
    if (env && wx.cloud)
      wx.cloud.init({ env });
  }
});
