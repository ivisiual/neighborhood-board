#!/usr/bin/env node
'use strict';

// 微信体验版复用本机 D001。默认检查配置文件；公网探测和配置渲染需显式选择。
const fs = require('node:fs');
const path = require('node:path');
const root = path.resolve(__dirname, '../..');
const mini = path.join(root, 'wechat-miniprogram');
const { normalizeTrialOrigin } = require(path.join(mini, 'miniprogram/trial-origin'));
const trial = require(path.join(mini, 'miniprogram/trial-config'));
const origin = normalizeTrialOrigin(trial.javaBase);
const keysFile = path.join(root, 'idea-app/.env.local.properties');

function check(ok, description) {
  console.log((ok ? '已就绪  ' : '待处理  ') + description);
  if (!ok) process.exitCode = 1;
}

function localConfig() {
  let privateText = '';
  try {
    privateText = fs.readFileSync(keysFile, 'utf8');
  } catch (error) {
    if (error.code !== 'ENOENT') throw error;
  }
  function value(key) {
    const match = privateText.match(new RegExp('^' + key + '[ \\t]*=[ \\t]*(.*)$', 'm'));
    return match ? match[1].trim() : '';
  }
  const project = JSON.parse(fs.readFileSync(path.join(mini, 'project.config.json'), 'utf8'));
  const {communityCode} = require(path.join(mini, 'miniprogram/config'));
  check(Boolean(origin), '体验域名（wechat-miniprogram/miniprogram/trial-config.js 的 javaBase）');
  check(/^wx[0-9a-f]{16}$/i.test(project.appid) && project.appid === value('WECHAT_APP_ID'),
    '小程序 project.config.json 的 appid 与 Java WECHAT_APP_ID 一致');
  check(Boolean(value('WECHAT_APP_SECRET')), 'Java 私有文件 idea-app/.env.local.properties 已填 WECHAT_APP_SECRET');
  check(Buffer.byteLength(value('WECHAT_IDENTITY_HMAC_KEY')) >= 32, '本机 Java 的住户身份映射密钥已就位');
  check(communityCode === 'D001', '体验联调使用已配置数据的小区 D001');
}

async function main() {
  const args = process.argv.slice(2);
  if (!args.length) {
    localConfig();
    return;
  }
  if (args.length !== 1 || !['--public', '--render-nginx'].includes(args[0])) {
    throw new Error('用法：node ops/wechat-trial/check.cjs [--public | --render-nginx]');
  }
  if (!origin) throw new Error('请先在 trial-config.js 填体验版 HTTPS 根地址。');
  if (args[0] === '--render-nginx') {
    const template = fs.readFileSync(path.join(__dirname, 'nginx.conf.template'), 'utf8');
    process.stdout.write(template.replaceAll('__TRIAL_HOST__', new URL(origin).hostname));
    return;
  }
  let response;
  try {
    response = await fetch(origin + '/api/v1/me', {redirect: 'error', signal: AbortSignal.timeout(8000)});
    const body = await response.json();
    check(response.status === 401 && body.code === 'UNAUTHENTICATED',
      '公网 HTTPS 已到达 Java 住户接口，未登录请求得到预期的 401');
  } catch {
    throw new Error('未从体验域名收到 Java 响应，请核对 DNS、证书、反代和本机转发。');
  }
}

main().catch(error => {
  console.error(error.message);
  process.exitCode = 1;
});
