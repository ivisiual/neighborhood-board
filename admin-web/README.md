# 邻里集运营管理台

Vue 3、TypeScript、Vite、Vue Router。浏览器只访问同源 `/api`，由开发服务器代理到本机 Java `http://127.0.0.1:8080`。会话 Cookie `NB_ADMIN_SESSION` 由浏览器保存，页面不读取它。

观察员可访问运营看板和每日明细。运营员和超级管理员可处理订单、住户、帖子与留言，并维护客服知识。超级管理员还可调整管理账号角色与启停、维护数据字典、变更三个功能开关和查阅操作审计。

## 启动

需要 Node.js 22 或更新，并且 Java 管理服务已经在 `8080` 监听。本机验收使用 `$HOME/.local/node-v24.23.0-darwin-arm64`（v24.23.0）；若 `node` 不在 `PATH` 里，先把该目录的 `bin` 加进去。在仓库根目录执行：

```sh
cd admin-web
npm ci
npm run dev
```

打开 <http://127.0.0.1:5173/admin/>。各页面均支持直接打开或刷新。系统管理入口包括 `/admin/accounts`、`/admin/dictionaries`、`/admin/flags`、`/admin/audit`。

在「社区运营 → 社区规则与客服知识」维护住户问答的规则。`/admin/rules` 和 `/admin/knowledge` 打开同一页面。「新增规则」可分章节撰写并保存草稿，预览后点击「发布」。新版索引成功后才替换当前生效版本。住户可从客服引用点开对应版本的原文，撤回后无法再打开。若已发布的规则未被客服检索到，且没有待发布的改动，可点击「重新同步」将原版本重新写入客服索引，不会生成新版本。

运营员和超级管理员可以在「新增规则」里上传 4 MB 以内的 TXT、Markdown、DOCX 或文字版 PDF。先预览切片，查看本小区的重复内容提示，再点「填入草稿」。文件预览中的搜索仅按关键词过滤切片。

「试问草稿」用于核对住户的问题会命中哪些段落。新增或编辑规则时，填好标题、各节标题和正文，输入「怎么取餐」等问题，查看命中章节、原文和检索得分。启用向量模型后还会显示向量相似度。试问一次最多检索 10 万字正文、返回 4 个切片，仅使用当前编辑内容和临时索引，不会保存、发布或调用聊天模型。修改问题或草稿后需重新试问。若已发布的取餐点是北门，编辑中改为南门，此时试问应命中南门，住户仍看到北门。

在本机用 localhost 或 127.0.0.1 打开 Vite 开发服务时，工具栏另有「Agent 调试台」链接。它打开本机 8020 端口上的独立演示库，需先启动 [Agent 调试台](../ai-agent/README.md)。验证当前小区的正式规则请使用住户端。

管理台端到端验收默认使用词项检索。配齐 Agent 向量依赖及 `ai-agent/.runtime/hf` 的 BGE 快照后，可在原验收命令前加 `AGENT_TEST_VECTORS=1`。此模式额外核对向量得分，缺少本地模型会直接报错。

在「系统管理 → 数据字典」维护[公共取餐点](http://127.0.0.1:5173/admin/dictionaries?type=pickup)和[内容处置原因](http://127.0.0.1:5173/admin/dictionaries?type=reason)。可新增、编辑名称及排序、启用或停用，点击「新表单预览」核对启用项。看不到菜单时，可在侧栏「需要切换账号」选择目标页面，确认退出后用有权限的账号登录，返回原页面。

开发账号 `demo-viewer`、`demo-ops`、`demo-super`，口令与 `idea-app/README.md` 里的本地种子相同。口令只从登录表单提交，不写进接口客户端。

## 检查

```sh
cd admin-web
npm test
npm run typecheck
npm run build
npm run preview
```

`preview` 同样监听 `127.0.0.1:5173` 并代理 `/api`。旧联调页仍是 <http://127.0.0.1:8080/admin.html>。

## 运营流程验收

在 `admin-web/` 执行 `npm run accept:operations`，脚本启动临时 PostgreSQL、Java 和前端，用 Chrome 验证真实操作及审计。执行条件及隔离数据库配置见 [V02 任务卡](../Requirement/协同/V02-订单审核与内容治理.md)。

V03 使用 `npm run accept:admin`，在隔离 PostgreSQL 上通过浏览器检查账号、配置、知识和审计。验收连接独立的真实 Python Agent，使用临时 SQLite 索引与 mock 模型；只对开发数据执行账号角色、开关等写操作。依赖与命令见 [V03 任务卡](../Requirement/协同/V03-权限配置知识与审计.md)。

## 小程序订单联调

先在 `idea-app` 运行 `./mvnw -DskipTests package`，然后在 `admin-web` 运行 `npm run accept:orders`。需要 JDK 21、Node.js 22 以上、已安装的前端依赖和 PostgreSQL 工具。若 `initdb`、`pg_ctl`、`psql` 未在 PATH 中，设置 `PG_BIN` 指向它们所在的目录。

脚本每次创建隔离库，用随机测试密码登录买家与供餐者。它模拟小程序宿主的弹窗和回包丢失，保留真实 Java HTTP 请求，核对取消、交接、页面回执、库存和动作流水。脚本不连接日常库。

## 历史菜单联调

在上述环境中装好 `ai-agent/.venv` 的依赖，运行 `npm run accept:menu-history`。脚本在临时库设置昨天和明天同名不同价的菜品，启动真实 Java 和 Python 服务，在 Node 中模拟微信宿主调用聊天页面。它核对截单和售罄记录、单价追问、旧卡失效、重选份数，并检查前后草稿数、订单数和每道菜的库存。 还会在同一会话切换到分块接口，核对拼接结果和页面的增量显示，丢弃一次后半段回包，再用原消息编号重试。
