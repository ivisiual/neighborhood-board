const { env } = require('./config');
const events = require('./client-events');
App({
  onLaunch() {
    if (!env) events.listen();
    if (env && wx.cloud)
      wx.cloud.init({ env });
  },
  onShow() { if (!env) void events.flush(); }
});
