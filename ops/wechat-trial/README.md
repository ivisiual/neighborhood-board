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

## 登录与账号切换

入口展示手机号和微信两种登录方式。选择微信登录后才调用 wx.login。手机号仅用于已分配的账号，开发用的四个号码只供本机模拟器直连。请保留反代标识请求头，勿将开发会话或管理员接口加入体验版转发名单。

更新模板后先在仓库根目录运行 `node --test ops/wechat-trial/routes.test.cjs`，再在目标机验证 Nginx 配置。登录后检查大厅列表、个人账号、退出和切换身份。修改密码成功后需要重新登录。不要在体验包、代理日志或截图里记录密码、登录 code 或令牌。

## 上传和手机验收

- 在微信开发者工具导入本项目的 `wechat-miniprogram/`。填完域名后重新编译并上传开发版本，在公众平台「版本管理」选为体验版，在「成员管理」添加测试微信为体验成员。普通模拟器继续用 `config.js` 的开发地址；手机开发版及体验版会使用 `trial-config.js`。验收时用手机正常扫码。
- 用测试微信首次进入后提交 D001 入区申请。在 Mac 的 Vue「住户审核」通过申请，再用同一手机刷新，核对身份和可订菜单。
- 本轮 D001 客服验收使用下方四题。另做订餐验收时，才选择餐食、生成草稿、点确认，并用「我的订单」与 Vue 订单页核对。确认会占用本机 D001 的测试库存。
- 记录体验版版本号、手机系统、时间、请求追踪号和订单号。登录失败先核对 AppID 与 Java 私有配置，网络失败先跑 `--public`。微信登录码、AppSecret 和会话令牌保留在各自的认证流程内。

## D001 真机四题

在微信中打开标记为「体验版」的邻里集，使用已获批的 D001 住户进入「邻里小帮手」。记录体验版版本号、手机型号、系统和测试时间。按原话逐题发送，前三题逐一点开引用，核对页面打开的章节和正文，再返回聊天页。末题核对回复及引用卡数量。全程使用微信住户登录。

| 住户原话 | 手机上要核对的结果 |
| --- | --- |
| 到了取餐点找不到人怎么办？ | 点引用，打开「到场后找不到帖主」。正文提示核对日期、餐别和约定位置，再回原帖留言联系供餐人。 |
| 第一次用邻里集，社区公约讲了些什么？ | 点引用，打开「社区公约总则」。正文能读到发帖、留言、公共地点交接和隐私约定。 |
| 没勾匿名，邻居能看到我的名字吗？ | 点引用，打开「匿名留言谁能看到」。正文写明默认情况下，本小区获批住户可见留言正文和群昵称。 |
| 迟到一小时扣多少钱？ | 现有示例没有收费标准。回复说明无法确定是否扣费或具体金额，引用卡为零。 |

示例版本以本机后台的已发布列表为准。每题记录实测答复、实际章节或引用数及打开结果。若失败，记录发生在登录、发消息还是打开原文，以及页面显示的追踪号，便于查 Java 和 Agent 日志。[本机同题基线与三篇知识版本](../../Requirement/协同/质量验收/D001-客服知识联调.md)

## 住户聊天流式转发

模板仅为 `POST /api/v1/chat/messages/stream` 关闭代理缓冲、压缩和缓存。原 `POST /api/v1/chat/messages` 兼容不支持分块的宿主。服务器更新模板后按上文检查配置并重载，再用微信开发者工具观察请求。首行应为 start，随后是多个 delta，最后的 done 才包含回复和可操作卡片。检查主动上滑、断流重试和切换账号时旧消息是否消失。不要将登录凭据或聊天正文复制进日志。
