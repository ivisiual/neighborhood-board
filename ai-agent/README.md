# 邻里集 AI Agent

住户可以咨询小区规则，查看可订餐食与本人订单，或在补齐菜品、餐别和份数后取得草稿。确认按钮由小程序直接调用 Java。

在 Java 联调模式下，问“昨天有什么饭”会按上海日期读取本小区仍公开的已截单或售罄菜单。问今天时优先显示可订餐食，指定餐次已无可订餐食时再查当天记录。历史菜单只能回看，支持继续问“那晚餐呢”“第一份多少钱”和“下一页”。重新问“明天有什么饭”会刷新可订菜单。离线演示没有历史数据。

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

验证真实模型时，在本目录运行 `.venv/bin/python -B eval/verify_live_model.py`。脚本使用当前模型配置、演示餐食和临时数据库，实际验证菜单、取消规则引用，以及人为缩短模型响应时限后的回退。输出只列出模型名、函数、业务工具、响应类型和耗时。一次完整验收最多发出四次模型请求。

详细联调文档在项目负责人的 IDEA 工作区 `Requirement/协同/AI-Agent/`。Python 服务的实时接口契约见启动后的 `/openapi.json`。

## 本地闲聊技能

订餐助手的 `casual_chat` 技能在 [agent.yaml](profiles/meal_ordering/agent.yaml) 中启用。可按饮食类别补充品牌或食物别名。LangGraph 在规则检索前识别明确的日常闲聊，允许紧接着追问同一品牌的门店或折扣。切换话题后不再沿用该指代。关闭技能时从 skills 中移除 `casual_chat`。

例如“我想吃麦当劳”会收到轻松的回应。“那附近有吗”会建议用地图按距离查找。“邻居发过麦当劳拼单吗”仍使用住户可见的帖子。本地闲聊不访问外部搜索，不获取定位，不创建订单，也不会把闲聊当作社区规则引用。覆盖范围见[路由测试](tests/test_casual_chat.py)。

## 住户问答正文

邻里订餐助手的[知识正文](profiles/meal_ordering/knowledge.yaml)包含 9 篇、23 节，覆盖取餐、社区公约、留言可见范围、闲置和拼单。每节都能作为小程序可打开的引用。离线演示加载这些样稿。连接 Java 时，Agent 使用管理员在对应小区已发布并完成索引的版本。

在本目录可列出全部文档，或导出单篇的后台草稿 JSON：

```sh
.venv/bin/python src/main.py export-knowledge
.venv/bin/python src/main.py export-knowledge --document community_charter
```

[22 道住户实问](profiles/meal_ordering/eval/knowledge.json)同时检查章节引用、资料缺失、本人订单和他人隐私。运营校对、逐篇发布和验收步骤在项目负责人的 IDEA 工作区 `Requirement/协同/AI-Agent/住户知识内容与验收.md`。

## 切换助手

同一套代码用 `AGENT_PROFILE` 或 `--profile` 选择助手。不设置时是邻里订餐。聊天内容不能切换助手或打开未声明的工具。

```sh
AGENT_PROFILE=meal_ordering .venv/bin/python src/main.py demo --profile meal_ordering
AGENT_PROFILE=after_sales .venv/bin/python src/main.py demo --profile after_sales
```

`instructions.md` 存放本地维护说明。需要指导外部模型时，在 `agent.yaml` 显式设置可发给模型服务商的 `model_instructions`。该字段同时用于意图判断和证据选择，实际可选意图仍由当前助手启用的技能与流程决定。

售后政策是演示样本。只做知识问答的新助手，在 `profiles/<id>/` 增加 `agent.yaml`、`instructions.md`、知识文件和可选词表即可，不必改 Python。Java 入口不传该变量时仍是订餐。

## 查住户帖子

问「过去十天有人卖过猪脚饭吗」会按上海时区查发帖日期。问「今天想减肥」会找住户发布的清淡餐食和运动邀约，可以接着说「先看看吃的」。每轮通过 Java 的 `posts.read` 委托读取当前住户可见的帖子，最多引用三条，可点回原文。资料服务不可用或分页未取全时，聊天会提示重试。

`search_posts` 在助手配置中启用。问句分类在本机运行，基础分类器使用 72 个标注。安装可选向量依赖并备有固定版本 BGE 中文模型时，可使用 92 个标注训练的语义分类头。帖子正文按词组、物品和供需方向检索，历史记录与可订餐食分别查询。超过 10 页仍未读完时返回暂不可核实。

在本目录运行以下命令可复现训练并查看逐题评测。最后两个评测包含已记录的漏检。固定的问法、样例帖子和预期引用位于 `profiles/meal_ordering/eval/`。训练语义分类头需要本机 BGE 模型和向量依赖。

```sh
.venv/bin/python -B eval/train_post_intent.py --check
.venv/bin/python -B eval/train_post_semantic.py --check
.venv/bin/python -B eval/verify_post_http.py
.venv/bin/python -B eval/evaluate_post_search.py --suite transfer
.venv/bin/python -B eval/evaluate_post_dialogues.py
```
