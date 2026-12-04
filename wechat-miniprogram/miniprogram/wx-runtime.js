function readRuntime() {
  const api = typeof wx === 'undefined' ? {} : wx;
  let platform = '';
  let version = '';
  try {
    const device = api.getDeviceInfo ? api.getDeviceInfo() : api.getSystemInfoSync && api.getSystemInfoSync();
    platform = device && device.platform;
  } catch (_) {}
  if (api.getAccountInfoSync) {
    try {
      const account = api.getAccountInfoSync();
      version = (account && account.miniProgram && account.miniProgram.envVersion) || 'unknown';
    } catch (_) { version = 'unknown'; }
  }
  return { platform, version };
}

module.exports = { readRuntime };
