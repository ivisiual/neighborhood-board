// 体验版只接受标准 HTTPS 端口上的 DNS 域名。微信运行时和本地预检共用此规则。
function normalizeTrialOrigin(value) {
  if (typeof value !== 'string') return '';
  const match = /^https:\/\/([a-z0-9.-]+)\/?$/i.exec(value.trim());
  if (!match) return '';
  const host = match[1].toLowerCase();
  const labels = host.split('.');
  const suffix = labels[labels.length - 1];
  const label = /^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?$/;
  if (host.length > 253 || labels.length < 2 || !labels.every(part => label.test(part))) return '';
  if (!/^(?:[a-z]{2,63}|xn--[a-z0-9-]+)$/.test(suffix) || ['localhost', 'local'].includes(suffix)) return '';
  return 'https://' + host;
}

module.exports = { normalizeTrialOrigin };
