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

打开 <http://127.0.0.1:5173/admin/>。各页面均支持直接打开或刷新。系统管理入口包括 `/admin/accounts`、`/admin/dictionaries`、`/admin/flags`、`/admin/audit`，客服知识入口为 `/admin/knowledge`。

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
