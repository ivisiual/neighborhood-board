# 邻里集 AI Agent

住户可以咨询小区规则，查看可订餐食与本人订单，或在补齐菜品、餐别和份数后取得草稿。确认按钮由小程序直接调用 Java。

在本目录使用 Python 3.12 运行离线演示。

```sh
python3.12 -m venv .venv
.venv/bin/python -m pip install -r requirements.lock
.venv/bin/python src/main.py demo
```

详细联调文档在项目负责人的 IDEA 工作区 `Requirement/协同/AI-Agent/`。Python 服务的实时接口契约见启动后的 `/openapi.json`。
