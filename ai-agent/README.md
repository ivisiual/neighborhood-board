# 邻里集 AI Agent

住户可以咨询小区规则，查看可订餐食与本人订单，或在补齐菜品、餐别和份数后取得草稿。确认按钮由小程序直接调用 Java。

在本目录使用 Python 3.12 运行离线演示。

```sh
python3.12 -m venv .venv
.venv/bin/python -m pip install -r requirements.lock
.venv/bin/python src/main.py demo
```

本机联调时，在 `ai-agent/.env` 填写 OpenAI 模型配置，该文件由 Git 忽略。
```dotenv
LLM_PROVIDER=openai
LLM_MODEL=gpt-4.1-mini
LLM_API_KEY=
```

配置好 Java 服务间凭据后，用 `.venv/bin/python src/main.py serve --port 8010` 启动。在未导出 `LLM_PROVIDER` 且上述文件已经存在时，本地服务在每轮新消息读取文件。Key 留空时可用 mock 验证 Java 链路，填入后保存，下一条新消息即使用配置的模型。进程里显式设置的 `LLM_PROVIDER` 继续走原环境变量配置。离线 demo 仍使用 mock。

详细联调文档在项目负责人的 IDEA 工作区 `Requirement/协同/AI-Agent/`。Python 服务的实时接口契约见启动后的 `/openapi.json`。
