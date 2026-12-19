# 邻里集 Java 后端（B01、B02、B03、I01）

Java 21、Spring Boot 4.1.3、JDBC、Flyway、PostgreSQL 16。提供就绪探针、开发会话、本人资格、可订餐食查询、手动预订，住户客服、已发布规则原文、给 Python 的内部工具，以及管理台会话、运营处置、字典、功能开关、看板和审计。小程序页面、离线运营原型和 Python 代理不在本模块。`dev`/`test` 另有同源联调页 `/admin.html`，生产配置不注册该页面。

## 环境

| 项 | 要求 |
| --- | --- |
| JDK | 21。本机若没有系统 JDK，可使用 IntelliJ JBR：`/Applications/IntelliJ IDEA.app/Contents/jbr/Contents/Home` |
| 构建 | 模块内 Maven Wrapper（Maven 3.9.11）。在 `idea-app/` 执行 `./mvnw` |
| 数据库 | PostgreSQL 16。有 Docker 时用本目录 `compose.yaml`；没有 Docker 时用下面的嵌入式 PostgreSQL 16.9 |
| 配置 | 复制 `.env.example`。其中的口令和会话密钥只是本地占位，生产必须更换 |

```sh
export JAVA_HOME="/Applications/IntelliJ IDEA.app/Contents/jbr/Contents/Home"
export PATH="$JAVA_HOME/bin:$PATH"
cd idea-app
```

## 数据库

本机 `neighborhood_dev` 已有 D001 开发种子时，可在本目录手动执行下方命令，补齐含今天在内的 30 天演示帖。每天两条闲置和一条山姆拼单，由演示账号发布。脚本不创建订单，重复运行只补缺失的帖子，保留已有修改和关闭状态。住户聊天可用「前天有什么闲置」「那今天呢」「昨天有哪些拼单」核对发帖日期和引用。

```sh
PGOPTIONS='-c board.seed_mode=development' psql -X -v ON_ERROR_STOP=1 -h 127.0.0.1 -U board -d neighborhood_dev -f scripts/seed-listings.sql
```

有 Docker：

```sh
docker compose up -d
```

此时使用 `.env.example` 中的 `localhost:5432/neighborhood_dev`，用户 `board`，口令 `board`。

没有 Docker 时，用测试依赖里的 PostgreSQL 16.9 二进制监听 `127.0.0.1:54329`，库名和用户都是 `postgres`，认证为 trust。进程保持前台，中断后关闭数据目录。

```sh
./mvnw -q -DskipTests test-compile org.codehaus.mojo:exec-maven-plugin:3.5.0:java \
  -Dexec.classpathScope=test \
  -Dexec.mainClass=com.neighborhood.board.support.LocalPostgres \
  -Dexec.args=54329
```

另一个终端覆盖数据源后再启动应用：

```sh
export SPRING_DATASOURCE_URL=jdbc:postgresql://127.0.0.1:54329/postgres
export SPRING_DATASOURCE_USERNAME=postgres
export SPRING_DATASOURCE_PASSWORD=postgres
```

Flyway 按文件名执行 `classpath:db/migration/V001__community.sql`、`V002__orders.sql`、`V003__administration.sql` 和 `V004__chat.sql`，历史表在 `board`。开发种子 `db/dev/seed.sql` 与 `db/dev/seed-admin.sql` 只在 `dev`/`test` 且 `app.seed.enabled=true` 时装载，不进入 Flyway 版本。管理演示口令由应用的 `PasswordEncoder` 在装载时写入，不写进种子文件。

## 启动

```sh
export SPRING_PROFILES_ACTIVE=dev
export APP_SECURITY_SESSION_KEY=dev-only-not-for-production
# 可选。固定时钟后，种子里的「番茄牛腩饭」截单为该时刻加 2 小时。
export APP_CLOCK=2026-12-02T12:00:00+08:00
export APP_SEED_NOW=2026-12-02T12:00:00+08:00
./mvnw -q spring-boot:run
```

默认端口 `8080`。`dev`/`test` 打开 Swagger 和 `POST /api/v1/dev/sessions`。`prod` 不注册演示会话，并关闭 `/swagger-ui.html`、`/v3/api-docs` 及其分组；会话密钥为空、过短或等于 `dev-only-not-for-production`、`test-only-session-key-32b`、`change-me` 时拒绝启动。微信换码的三项独立配置见下节。固定时钟 `2026-12-02T12:00:00+08:00` 时，「番茄牛腩饭」截单为 `2026-12-02T14:00:00+08:00`，两份草稿合计 3600 分，有效期到 `2026-12-02T12:10:00+08:00`。

## 手机号登录与账号管理

手机号密码登录使用已分配的住户身份。客户端向 `POST /api/v1/auth/phone` 提交 phone、password 和 communityCode，再通过 `GET /api/v1/me` 获取该小区的当前资格。未开放手机号自助注册、自动绑定或短信验证码。微信和手机号登录都可通过 `POST /api/v1/auth/logout` 退出当前会话。使用手机号登录后可以向 `POST /api/v1/auth/password` 提交 currentPassword、newPassword，成功后同一身份在各小区的现有登录均需重新验证。

本机 D001 已有开发种子时，在仅启用 dev 的 Java 进程设置 `APP_PHONE_DEMO_ENABLED=true`。首次补种通过环境变量 `APP_PHONE_DEMO_PASSWORD` 提供初始密码。四个凭据落库后移除该变量，后续重启保留改过的密码。仅支持本机数据库和本机直连，代理转发和非开发环境禁用测试凭据。已有日常库可保留 `--app.seed.enabled=false`。

| 开发手机号 | D001 身份 |
| --- | --- |
| 13900001001 | 已审核住户 |
| 13900001002 | 供餐住户 |
| 13900001003 | 待审核 |
| 13900001004 | 资格已撤销 |

用独立、保密、稳定的 `APP_SECURITY_PHONE_KEY` 计算手机号查询摘要。轮换会话密钥不会影响账号查找。切勿直接替换手机号密钥，已有摘要无法从库内还原号码。正式环境缺少独立密钥时手机号登录不可用。勿提交本机配置、密码和令牌。

在 admin-web 运行 `npm run accept:accounts` 进行隔离库改密验收，`npm run accept:membership` 使用本机微信换码替身验证入区、审核及重新登录。前置环境同其他后台集成测试。

## 微信登录与入区

`POST /api/v1/auth/wechat` 接收 `code` 和 `communityCode`，返回住户 Bearer 会话。`GET /api/v1/me` 读取实时审核状态；`POST /api/v1/membership/applications` 接收 `nickname`、可选的 `building` 与 `source`（direct 或 invite）。管理员使用现有 Vue 住户审核页。开发种子的小区编码为 D001、D002。

Java 启动环境需要以下三个值。本机 IDEA 的 BoardApplication 从 Git 忽略的 `.env.local.properties` 读取；其他环境可设置同名环境变量。

| 配置名 | 用途 |
| --- | --- |
| WECHAT_APP_ID | 与微信开发者工具内实际选择的小程序 AppID 一致。 |
| WECHAT_APP_SECRET | 微信公众平台上该小程序的 AppSecret，仅供服务端换码。 |
| WECHAT_IDENTITY_HMAC_KEY | 本系统用于识别同一住户的独立密钥，至少 32 字节。部署时可用 `openssl rand -hex 32` 生成一次并持续保管；直接更换会导致旧住户无法匹配。 |

微信换码调用官方 HTTPS 接口，缺少配置时登录返回 503。本地完整验收在 test 配置下使用一次性 code 替身。[微信登录服务端文档](https://developers.weixin.qq.com/miniprogram/dev/server/API/user-login/api_code2session.html)

## 住户图片与留言详情

### 给本机演示帖补封面

先按上文补齐 D001 演示帖并启动 Java 开发服务。下列命令在 `idea-app` 目录执行，使用邻里助手已有的 Python 环境（含 psycopg 和 httpx）。脚本固定连接本机 `neighborhood_dev`，沿用 libpq 的 `PGPORT`、`PGUSER` 和本机密码文件，默认用户为 `board`。Java 端口可加 `--port 8081` 指定。

```sh
../ai-agent/.venv/bin/python -B scripts/seed-demo-photos.py
../ai-agent/.venv/bin/python -B scripts/seed-demo-photos.py --apply
```

第一个命令只列出待补图帖子。第二个命令为已审核的演示供餐人上传 `scripts/demo-photos` 中的 AI 生成样图，核对原图和缩略图后，将每张图绑定到对应帖子的首位。会匹配保温杯、换鞋凳、芝士面包拼单，以及已有演示菜单里的韭菜鸡蛋水饺和白灼虾仁西兰花饭。同一菜名跨日期可命中多条。只处理初始版本、仍开放且未截止的指定开发种子。已配图的帖子原样保留，未匹配的图片不会创建新帖。

图片使用下方私有存储和读取权限。异常时整批绑定回滚，未绑定的临时文件由后端按暂存到期时间清理。运行 `./mvnw -o -B -Dit.test=DemoPhotosIT,ResidentMediaIT verify` 可在隔离数据库和临时图片目录验证补图、重复导入和跨小区访问限制。

### 上传和读取

已审核住户通过 `POST /api/v1/photos` 上传单个名为 `file` 的 multipart 文件，并携带 `Idempotency-Key`。返回 `201 {"photoId":"…"}`。后端按文件实际内容读取 JPEG、PNG 或 WebP，单张最多 8 MiB、2400 万像素且最长边不超过 16384 像素。上传内容不同须换用新键。原件和长边最多 320 像素的 JPEG 缩略图保存在 Java 私有目录；可用 `PHOTO_STORAGE_ROOT` 指定。默认目录为 `~/.neighborhood-board/private-photos`，应与数据库一同备份。

`GET /api/v1/photos/{id}` 默认返回缩略图，`?variant=original` 返回原文件。未绑定图片仅上传者在 24 小时内能读，发布绑定后按小区及原帖可见性读取。图片响应禁止客户端缓存。Java 后台定期分批清理到期未绑定的文件。上传、绑定和图片读取均需使用同一小区的有效住户身份。

`GET /api/v1/comments/{id}` 在留言和所属帖子可见时返回上下文。留言者和帖主可见 `privateAuthor` 的昵称以及该留言自行填写的楼栋、房号，其他住户响应中省略此字段。历史私密留言仅对原有范围开放；隐藏留言、已下架帖子及跨区资源返回 404。本机验收可在此目录运行 `./mvnw -Dit.test=ResidentMediaIT verify`，测试会创建隔离的 PostgreSQL 与图片目录。

## 每日销量和订单对账

- 已审核住户使用 `GET /api/v1/meal-rankings?date=2026-12-18&slot=dinner`。必填下单日，不能晚于上海今天。省略 slot 查询全天，可选 lunch 或 dinner。返回 date、slot 和 items，每道餐食含 title、rank、portions。仅统计本区公开、启用的供餐和有效订单，按去除首尾空格的菜名合并，份数降序，同份数同名次并按菜名稳定排序，最多返回三道。Agent 的统计工具复用同一查询，仅返回名次和菜名。
- 有 `orders.read` 权限的管理员使用 `GET /api/v1/admin/metrics/order-ledger?from=2026-12-01&to=2026-12-20`。与看板采用相同的下单时间窗口，含起始日、不含结束日。默认近 7 天，最多 366 天。可选 source 为 manual 或 agent。daily 按日补零，submitted 汇总所有提交，另按快照时刻的状态分为 pending、completed、cancelled。每组返回 orders、qty 和 fen，分别是单数、份数和订单金额（分）。使用订单快照，不代表实际收款。
- [本机开发订单准备与复测](scripts/demo-orders.md)。运行 `./mvnw -o -B -Dit.test=DemoOrdersIT,IntelligentServiceIT,AdminOperationsIT verify` 可在临时数据库复测。

## 查询示例

健康检查：

```sh
curl -sS -D - http://127.0.0.1:8080/actuator/health/readiness
```

数据库可用时 HTTP 200，正文 `{"status":"UP"}`。

匿名查询餐食，HTTP 401，正文只有 `code`、`message`、`traceId`：

```sh
curl -sS -D - http://127.0.0.1:8080/api/v1/offers
```

已审核住户。先取会话，再查询；令牌只在响应里出现，库中保存的是散列。

```sh
curl -sS -D - -H 'Content-Type: application/json' \
  -d '{"persona":"approved"}' \
  http://127.0.0.1:8080/api/v1/dev/sessions

curl -sS -D - -H "Authorization: Bearer <accessToken>" \
  http://127.0.0.1:8080/api/v1/me

curl -sS -D - -H "Authorization: Bearer <accessToken>" \
  http://127.0.0.1:8080/api/v1/offers
```

待审住户查询餐食返回 HTTP 403，`code` 为 `MEMBER_PENDING`，响应中没有餐食字段：

```sh
curl -sS -D - -H 'Content-Type: application/json' \
  -d '{"persona":"pending"}' \
  http://127.0.0.1:8080/api/v1/dev/sessions
```

手动预订。写接口都要带 `Idempotency-Key`。同一买家、同一键、同一内容返回原来的草稿或订单；换内容复用键返回 409 `IDEMPOTENCY_CONFLICT`。草稿不占库存。

```sh
curl -sS -D - -H "Authorization: Bearer <accessToken>" \
  -H 'Content-Type: application/json' \
  -H 'Idempotency-Key: draft-tomato-2' \
  -d '{"offerId":"00000000-0000-4000-8000-000000000301","slot":"dinner","qty":2}' \
  http://127.0.0.1:8080/api/v1/order-drafts

curl -sS -D - -H "Authorization: Bearer <accessToken>" \
  -H 'Idempotency-Key: confirm-tomato-2' \
  -X POST \
  http://127.0.0.1:8080/api/v1/order-drafts/<draftId>/confirm

curl -sS -D - -H "Authorization: Bearer <accessToken>" \
  "http://127.0.0.1:8080/api/v1/orders?draftId=<draftId>"

curl -sS -D - -H "Authorization: Bearer <accessToken>" \
  -H 'Idempotency-Key: cancel-tomato-2' \
  -X POST \
  http://127.0.0.1:8080/api/v1/orders/<orderId>/cancel
```

供餐帖主用 `persona=seller` 的令牌完成交接：`POST /api/v1/orders/<orderId>/complete`，同样带 `Idempotency-Key`。交接清单是 `GET /api/v1/seller/orders`。待审住户建草稿返回 403 `MEMBER_PENDING`。匿名请求返回 401。

Swagger UI：<http://127.0.0.1:8080/swagger-ui.html>。Authorize 只填令牌，不填 `Bearer` 前缀。公开分组 JSON：<http://127.0.0.1:8080/v3/api-docs/public-admin>。

### 小程序订单履约与重试

- 买家和供餐者均可用 `GET /api/v1/orders/{id}` 读取本人订单和 `history`。同区旁人、跨区住户或买卖角色用反时返回 404。已撤权的有效会话返回 403 `MEMBER_REVOKED`，令牌已注销则返回 401。
- 已提交的订单由买家取消或供餐者完成交接。截单阻止新预订，原订单仍能取消，返库不会重新开放预订。供餐日前能否登记交接仍待确认，沿用原行为。
- 取消与交接各自保存本次操作的 `Idempotency-Key`，弱网重试沿用原键。同一操作把原键用于另一单会返回 409 `IDEMPOTENCY_CONFLICT`。相反终态竞争返回 409 `ALREADY_FINAL`，此时重新获取详情，不在客户端自行增减库存。
- 2026-12-15 隔离复验。旧实现中，先通过鉴权、再等待事务锁的请求可能在撤权已提交后仍成功。取消、交接、重放取消、重放确认和重放草稿五例均复现 200。现在每次事务尝试先锁定并复核调用人成员资格，再处理幂等记录，撤权先提交时五例均返回 403。原订单、库存、动作和事件保持不变。
- 在 `idea-app` 运行 `./mvnw -o -B verify -Dit.test=OrderTransactionIT` 复跑 14 项订单集成测试。两连接通过 PostgreSQL 锁等待同步，覆盖并发撤权、同键双击、截单时取消和互斥终态。使用隔离库和随机端口，不依赖日常订单。完整回归运行 `./mvnw -o -B verify`。
- 完整回归还依赖本机的 `../Requirement`（数据库设计、OpenAPI 和比对脚本）、带 PyYAML 的 python3 及 `../ai-agent/.venv`。新检出且缺少这些资料时，可独立运行上面的订单集成测试。离线模式要求 Maven 依赖已缓存。

## 管理台

演示账号 `demo-super`、`demo-ops`、`demo-viewer`，口令都是 `demo-local-only`，只在开发种子里存在。会话 Cookie 名 `NB_ADMIN_SESSION`，HttpOnly、SameSite=Lax。写请求再带由该 Cookie 派生的 `X-CSRF-Token`。先读 CSRF，登录后 Cookie 会轮换，要再读一次。HTTPS 部署设置 `APP_ADMIN_COOKIE_SECURE=true`；本地 HTTP 保持默认关闭。

```sh
curl -sS -c /tmp/nb-admin.txt http://127.0.0.1:8080/api/v1/admin/csrf
curl -sS -b /tmp/nb-admin.txt -c /tmp/nb-admin.txt \
  -H 'Content-Type: application/json' \
  -H 'X-CSRF-Token: <token>' \
  -d '{"username":"demo-viewer","password":"demo-local-only"}' \
  http://127.0.0.1:8080/api/v1/admin/session
curl -sS -b /tmp/nb-admin.txt \
  'http://127.0.0.1:8080/api/v1/admin/metrics?from=2026-12-02&to=2026-12-03'
```

观察员可以看看板，查看订单返回 403 `FORBIDDEN`。运营员可以审住户、处置帖子和留言、登记交接。超级管理员才能改账号、功能开关、字典和审计。改角色或停用会在同一事务里作废该账号的旧会话。`booking` 关闭后不能新建草稿或首次确认，已有订单仍可查询和由管理台完成。看板的 `from` 含当天、`to` 不含结束日；统计截至 `asOf` 包含恰好等于该时刻的订单、草稿和事件。

浏览器联调打开 <http://127.0.0.1:8080/admin.html>。打开和刷新只恢复当前会话，并按角色读取该角色可见的列表。退出或更换账号会清空已展示的住户、订单、账号、审计和操作记录。观察员只看看板和埋点，不显示管理按钮，也不请求订单等受限接口。近 7 天和近 30 天按服务端 `asOf` 的北京时间计算，看板和埋点使用同一次选择的区间。转化率和引用率在分母为零时显示无数据。登记交接使用页面上选中的订单和版本。撤权从已通过住户中选择。审计列出操作者、对象、原因和时间。生产配置没有这个地址。

契约比对需要 PyYAML：

```sh
python3 Requirement/harness/verify-b01-openapi.py idea-app/target/b01-public-admin.json
```

集成测试会把运行中的公开分组写到 `idea-app/target/b01-public-admin.json`。

## I01 智能客服

`IntelligentServiceIT` 启动嵌入式 PostgreSQL 16.9、本模块和 `ai-agent/.venv` 里的 Python 3.12。Python 使用 `AGENT_MODE=java`、`LLM_PROVIDER=mock`。Java 业务时钟和种子固定在当天上海时间 12:00，委托令牌仍用系统时间。单独复跑：

```sh
export JAVA_HOME="/Applications/IntelliJ IDEA.app/Contents/jbr/Contents/Home"
export PATH="$JAVA_HOME/bin:$PATH"
cd idea-app
./mvnw -B -Dit.test=IntelligentServiceIT verify
```

2026-12-03 01:14，仓库根目录的 `sh Requirement/harness/verify-backend.sh all` 通过：小程序 29 项，Java 32 项（B01 8、B02 7、B03 8、I01 9）。本机默认 PATH 没有 Node，该次把 Node.js 22.23.4 放进 PATH 后再执行脚本。未配置已授权的真实模型，真实模型轮次记为待验。脱敏样例和追踪号在 `Requirement/协同/I01-智能客服与下单-Java联调.md`。

## 测试

在仓库根目录：

```sh
sh Requirement/harness/verify-backend.sh all
```

`baseline` 跑小程序既有用例。`backend` 用 Failsafe 跑 `BackendFoundationIT` 的六项：迁移、就绪探针随数据库断开与恢复、已审核餐食、未登录/待审/撤权、Swagger 契约、生产配置隐藏文档和演示令牌。同一轮还会跑 `OrderTransactionIT`、`AdminOperationsIT` 和 `IntelligentServiceIT`。订单测试覆盖两份 3600 分、同键去重、最后一份并发、取消只返库一次、改价、截单、下架和预订开关。管理测试覆盖三类角色、CSRF、看板对账、客户端事件、管理台完成与并发、住户审核、匿名留言、历史原因、旧会话失效、功能开关、知识索引失败与撤回、取餐字典和跨小区 404。测试使用嵌入式 PostgreSQL，不依赖本机 Docker。

## 历史菜单只读查询

Agent 查询“昨天有什么饭”时，请按上海供餐日调用 `GET /internal/tools/menu-history?serviceDate=2026-12-14&limit=100`。服务端要求服务 Bearer 和具有 `offers.read` 的住户委托。仅接受上海当天或过去的日期，每页 1 至 100 条，默认 100。逐页传入上次的 `nextCursor`，返回 null 时结束。游标不可跨小区、住户或供餐日复用。

结果仅含 `title`、`serviceDate`、`slots` 和 `unitPriceFen`。餐食必须已截单（含截单时刻）或已售罄，仍启用，关联帖子已发布且处于 open 状态，供餐人与查阅者均须为同小区已审核住户。回顾菜单不提供下单入口。查可订菜单仍调用 `GET /internal/tools/offers`。Java 契约见 `src/main/resources/openapi/internal.yaml` 的 `MENU_HISTORY`，保留原 I01 四项内部操作验收。

2026-12-15 本机复验中，旧版两条新增用例均返回 404。补齐后，隔离库执行 `./mvnw -o -B verify` 通过 3 项单元测试与 83 项集成测试。只读查询 D001 的 12 月 14 日，历史菜单返回午餐番茄牛腩饭 2350 分、晚餐红烧猪脚饭 1950 分，当日可订列表为空。后续由 Agent 和小程序复核住户实际问答。

## 餐食人气排行

Agent 回答“最近小区里什么吃的最火”时调用 `GET /internal/tools/meal-popularity?fromDate=2026-12-13&toDate=2026-12-19`。服务端核验服务 Bearer 和带 `offers.read` 的住户委托。日期以订单提交时的上海自然日为准，起止日都计入，最多 31 天，截止日不晚于今天。可选 `slot=lunch` 或 `slot=dinner`。

只统计本小区仍公开且启用、供餐者仍有资格的餐食。合并同名菜的已提交和已完成订单，按预订份数降序列出最多三道菜。同份数并列，按菜名排列。每项仅含 `title` 和 `rank`，`nextCursor` 固定为空。排行不代表当前仍可订，具体餐次、库存和价格以可订菜单为准。

## 客服流式接口

`POST /api/v1/chat/messages/stream` 接收旧接口的 JSON 请求和同一住户 Bearer。请求头可使用 `Accept: application/x-ndjson`，在流开始前，验证失败返回 HTTP 错误和 JSON，限流保留 Retry-After。成功时按 UTF-8 和换行解析，不能把一个网络包当作一帧。

Java 在调用 Agent 之前立即 flush 第一行 `start`。Agent 仍返回完整对象。Java 再次检查住户资格、会话、客服开关、消息关联和回复格式，去掉内部事件后按短语发送 `delta.text`，每行单独 flush。完整卡片只在 `done.reply` 提供。流内出错用 `error` 结束，断线或缺终止帧请用原 messageId 和相同请求重试。流式与普通接口共享幂等记录和每分钟额度。契约在 `src/main/resources/openapi/public-admin.yaml` 的 `CHAT_STREAM`。

2026-12-15 本机隔离复验。旧版未注册路径，4 组测试首先复现 404。新增 `ChatStreamIT` 以阻塞的本机 Agent 替身验证首行早于上游响应，检查异常、流中撤权、退出与客服开关。使用 `IntelligentServiceIT` 运行真实 Python 进程和 mock 模型，流式重放和旧接口重试只生成一份草稿，订单数和库存不变。复跑命令为 `./mvnw -o -B verify -Dit.test=ChatStreamIT,IntelligentServiceIT`。 全量执行 `./mvnw -o -B verify` 通过 3 项单元测试与 90 项集成测试，无跳过。
