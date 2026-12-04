# 邻里集微信体验版真机联调

本轮使用 D001「梧桐里」的现有周菜单和客服知识。手机经莱卡云的 HTTPS 测试域名进入本机 Java；审核继续在本机 Vue 管理台完成。测试期间保持这台 Mac、Java、PostgreSQL、Agent 和 SSH 转发在线。

## 填写位置

| 填什么 | 在哪里填 | 本轮设置 |
| --- | --- | --- |
| 体验域名 | [小程序 trial-config.js](../../wechat-miniprogram/miniprogram/trial-config.js) 的 `javaBase` | 填 HTTPS 根地址，格式如 `https://wx-test.example.com`，将示例域名换成自己的测试子域名。接口路径由客户端拼接。 |
| request 合法域名 | 微信公众平台 → 小程序 → 开发管理 → 开发设置 → 服务器域名 → request 合法域名 | 填同一个 HTTPS 根地址并保存。[腾讯配置指引](https://cloud.tencent.com/document/product/1811/123088) |
| 微信 AppID | [微信项目配置](../../wechat-miniprogram/project.config.json) 的 `appid`，以及本机 `idea-app/.env.local.properties` 的 `WECHAT_APP_ID` | 两处须对应公众平台上准备上传体验版的小程序。当前本机两处已一致。 |
| 微信 AppSecret | 本机 `idea-app/.env.local.properties` 的 `WECHAT_APP_SECRET=` | 填同一小程序的密钥，保存后在 IDEA 重新运行 `BoardApplication`。该文件已被 Git 忽略。保留已有 `WECHAT_IDENTITY_HMAC_KEY`，已有微信住户以它识别身份。[微信凭据位置](https://cloud.tencent.com/document/product/1441/62651) |

从仓库根目录执行 `node ops/wechat-trial/check.cjs`。它检查填值、AppID 一致性和本机小区编码，输出就绪状态。微信是否接受密钥，需用手机实际登录确认。

## 连接测试域名

1. 在 DNS 服务商将测试子域名解析到莱卡云服务器，为该域名准备公开信任的 TLS 证书及完整链，云安全组允许 HTTPS 443。手上已有证书可沿用。
2. 在仓库根目录执行下面的渲染命令。成功后，将生成的文件放入云服务器 Nginx 的 `http` 配置包含目录（例如 `/etc/nginx/conf.d/`）。模板默认使用 `/etc/letsencrypt/live/<测试主机名>/fullchain.pem` 和 `privkey.pem`。证书存于其他目录时在生成文件中改这两行。

   ```sh
   node ops/wechat-trial/check.cjs --render-nginx > /tmp/neighborhood-wechat-trial.conf
   ```

3. 在 Mac 使用自己的莱卡云 SSH 别名替换下面的 `YOUR_TRIAL_SSH_HOST`。转发的两端均绑定回环地址。云端 sshd 需要允许 remote forwarding，`GatewayPorts` 使用 `no` 或 `clientspecified`。保持这条 SSH 会话运行。在云端用 `ss -ltn 'sport = :18080'` 确认该端口仅监听 `127.0.0.1`。

   ```sh
   ssh -NT -o ExitOnForwardFailure=yes -o ServerAliveInterval=30 \
     -o ServerAliveCountMax=3 -R 127.0.0.1:18080:127.0.0.1:8080 YOUR_TRIAL_SSH_HOST
   ```

4. 在云端执行 `sudo nginx -t`，成功后重新加载 Nginx。在 Mac 的仓库根目录执行 `node ops/wechat-trial/check.cjs --public`，经公网请求住户接口。收到 Java 的未登录 JSON 和 401 表示 DNS、证书、Nginx、SSH 和 Java 已接通。该检查不发送住户或微信凭据。
5. 模板按 HTTP 方法和路径仅转发当前住户端用到的接口。Vue 审核在测试人员的 Mac 上打开，Agent 及数据库由本机 Java 连接。[本机住户审核](http://127.0.0.1:5173/admin/members) · [Nginx 模板](nginx.conf.template)

## 上传和手机验收

- 在微信开发者工具导入本项目的 `wechat-miniprogram/`。填完域名后重新编译并上传开发版本，在公众平台「版本管理」选为体验版，在「成员管理」添加测试微信为体验成员。普通模拟器继续用 `config.js` 的开发地址；手机开发版及体验版会使用 `trial-config.js`。验收时用手机正常扫码。
- 用测试微信首次进入后提交 D001 入区申请。在 Mac 的 Vue「住户审核」通过申请，再用同一手机刷新，核对身份和可订菜单。
- 在「邻里小帮手」问“到了取餐点找不到人怎么办？”，点引用并展开原文。选一份当天可订餐食，先看草稿，再由测试住户点确认。用「我的订单」回查，在 Vue 订单页核对同一笔和份数。这一步会占用本机 D001 的测试库存。
- 记录体验版版本号、手机系统、时间、请求追踪号和订单号。登录失败先核对 AppID 与 Java 私有配置，网络失败先跑 `--public`。微信登录码、AppSecret 和会话令牌保留在各自的认证流程内。
