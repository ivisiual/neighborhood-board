# 邻里集

[打开邻里集使用手册](docs/邻里集使用手册.md)，从小程序销量榜、连续提问到看板和订单对账，按示例逐项验证。

- [微信小程序](wechat-miniprogram/README.md)包含住户入区、发帖、订餐、订单与流式对话。
- [Java 后端](idea-app/README.md)提供住户、运营管理和助手工具接口。
- [管理台](admin-web/README.md)用于审核、订单、字典、社区规则与运营管理。
- [AI 助手](ai-agent/README.md)包含 LangGraph 对话、规则检索和本机调试工作台。

## 从干净克隆运行验收

使用 JDK 21、Python 3.12 和 Node.js 22 以上版本。在仓库根目录运行以下命令。Java 集成测试会启动临时数据库及 Python 助手，先准备 Python 虚拟环境。无需复制原电脑上的 Requirement 目录、日常数据库或私有配置文件。

```sh
python3.12 -m venv ai-agent/.venv
ai-agent/.venv/bin/python -m pip install -r ai-agent/requirements.lock
(cd ai-agent && PYTHONPATH=src LLM_PROVIDER=mock .venv/bin/python -B -m unittest discover -s tests)
(cd idea-app && ./mvnw -B clean verify)
node --test wechat-miniprogram/tests/*.test.js ops/wechat-trial/routes.test.cjs
(cd admin-web && npm ci && npm test && npm run build)
```

完整向量检索测试另需按助手文档准备 pgvector 和临时测试库。Java 的[契约验收基准](idea-app/src/test/contracts/README.md)随仓库提供。组装验证可按[管理台说明](admin-web/README.md)运行隔离环境的账号、订单与流式菜单联调。开发用菜单补数只在指定的本机开发库中按需执行。
