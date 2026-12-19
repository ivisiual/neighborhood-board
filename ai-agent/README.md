# 邻里集 AI Agent

问「最近小区里什么吃的最火」「大家都爱吃什么」可查餐食热度，默认统计含今天在内的近七天，支持「上周呢」「那晚餐呢」等追问，最多 31 天。按上海时间提交的有效预订份数统计，展示至多三道公开餐食，不提供个人记录。问「第一名还能订吗」会按菜名重新查询可订菜单。暂无预订排行时，助手可列出同名供餐帖的发布频次作参考。工作台和离线演示用独立的 30 天合成数据，工作台「真实模型调试」可调用云模型安排版式与追问建议，统计数据始终由工具提供。

本机住户 Agent 默认连接 8080。如果 IDEA 正在调试旧版 Java，且同一开发库的新版服务已在 8081 启动，可用 `LOCAL_JAVA_PORT=8081 .venv/bin/python -B scripts/local_resident.py` 对接新版内部工具。

住户可以咨询小区规则，查看可订餐食与本人订单，或在补齐菜品、餐别和份数后取得草稿。确认按钮由小程序直接调用 Java。

在 Java 联调模式下，问“昨天有什么饭”会按上海日期读取本小区仍公开的已截单或售罄菜单。问今天时优先显示可订餐食，指定餐次已无可订餐食时再查当天记录。历史菜单只能回看，支持继续问“那晚餐呢”“第一份多少钱”和“下一页”。重新问“明天有什么饭”会刷新可订菜单。离线演示没有历史数据。

在本目录使用 Python 3.12 运行离线演示。

```sh
python3.12 -m venv .venv
.venv/bin/python -m pip install -r requirements.lock
.venv/bin/python src/main.py demo
```

## 电脑上的 Agent 工作台

在本目录执行 `.venv/bin/python -B src/main.py studio` 后打开 [本机工作台](http://127.0.0.1:8020)。不用启动 Java 或微信开发者工具。各助手的演示库、偏好和评测报告保存在 `.runtime/studio/<助手 ID>/`。工作台是单机开发工具，仅绑定回环地址，不要做公网转发。只上传可公开的测试材料，沙盒操作不影响 Java 发布的知识。

1. **对话调试**。邻里和售后助手共用 LangGraph，使用演示供餐及合成帖子。配置好云端模型后默认选中「真实模型调试」，连续提问无需重新勾选。点击轮次可回看节点、工具、检索得分、最终引用和脱敏上下文。「模型调用」显示各次请求的状态、耗时和供应商返回的 Token 用量，未返回的用量标为未计量。页面加载、新会话、离线示例与常规评测均不会请求云端。主动发送和点击快捷问题可能计费。
2. **知识库**。上传 UTF-8 TXT、Markdown、DOCX 或文字 PDF（4 MB 以内，PDF 最多 60 页）。检查切片后点「已审核，发布到沙盒」，再用检索测试验证。可撤回上传的资料，或导出 JSON 草稿交给运营审核。扫描件须先做 OCR。
3. **长期记忆**。说「记住我不吃香菜，平时喜欢清淡一点」，新会话问「今天有什么好吃的？」。可以查看、修改、清空，也能在聊天中说「忘掉我的偏好」。按菜名排序及过滤不能保证实际配料。面板只管理演示住户。
4. **检索**。已安装 `requirements-vector.lock` 并缓存指定 BGE 快照时，工作台自动补齐向量，展示词项、余弦及精排得分。缺少模型时显示仅词项。得分不是概率。
5. **本地模型润色**。普通启动默认关闭。可选本机 Ollama 的 `127.0.0.1:11434/api/chat`，用环境变量 `STUDIO_LOCAL_MODEL` 指定已安装的本地模型（默认 `qwen3:4b`）。只发送白名单意图信号和公开摘录，检查措辞和引用版本。无服务或内容偏离时保留摘录。原服务仅显式设置 `AGENT_LOCAL_PHRASING=1` 才开启。
6. **评测中心**。点击「运行评测」，或执行 `.venv/bin/python -B eval/studio_report.py` 一次跑两套助手并写入历史报告。回归使用独立临时库，不读取自己的上传资料或偏好。报告只包含固定样例，不用于计算线上准确率。

邻里助手的意图专项分开显示调优集、两轮留出题的复测结果。首次留出测试分别命中 21/30 和 15/24，错题已用于修复，后续分数只代表固定回归。逐题核对最后一句的意图、实际工具和全程未生成预订草稿。另有 240 组组合测试检查发帖日期、帖子 ID 和排序，不计入专项样本量。

「餐食销量与追问」另含 20 组固定用例。试着先问「今天有什么闲置物品」，再问「昨天什么吃的卖的比较好」「那晚饭呢」。在执行链路中可以核对实际下单日期和餐次。16 组热度题会校验统计工具收到的范围，其余用例覆盖发帖、个人订单、切回菜单和拒绝披露买家名单。

可以连续试问「最近小区里什么吃的最火」「前天有什么闲置」「今天有什么闲置物品」「那昨天呢」「谁有闲置塑料杯」「怎么发布闲置」。前两类分别读餐食预订统计和本小区可见帖子，问发布条件则检索规则。按上海发帖日期回看时会标明已关闭的帖子，未指定日期时只列开放帖子。无结果时先询问是否换日期，确认后才会扩大范围。调试台使用合成数据，执行详情显示识别类别与发帖日期。命中分类浏览时，云端只收到类别、展示条数和是否指定日期，用于选择后续提示。

### 调试模式

- **真实模型调试**沿用助手的权限和工具。试问「到了取餐点找不到人怎么办？」查看意图判断和证据选择。再问「最近有人转租吗」「今晚有什么饭」，常规列表命中且尚未请求模型时，模型依据结果数量、餐次或租赁类别编排回复，本地填入菜名、价格和原帖。模型失败保留查询结果，面板记录失败状态。偏好、隐私拦截和部分本地指令不调用云端。
- **模型直聊**需主动选择，直接发送本次输入和同一会话最近三轮成功的直聊消息，按量计费。请勿输入隐私信息。直聊不使用业务工具、住户记忆或知识库，进出直聊均新建会话。服务仅在内存中保留最近 64 个直聊会话，每个助手单独计算。请求关闭服务商的响应存储。
- **按需规划**保留住户侧按需决策的路径，菜单直查可能跳过云端。**离线规划**使用 MockPlanner。未配置云模型时页面使用离线规划。API 调用默认离线，使用真实模型调试须同时传入 `live: true` 和 `modelDebug: true`，直聊使用 `live: true` 和 `direct: true`。

### 这台 Mac 上的本地 Qwen

运行 `sh scripts/local_studio.sh` 后打开 [工作台](http://127.0.0.1:8020)。脚本优先复用已启动的本机 Ollama；若未运行，就使用本机已准备的 `.runtime/local-llm/bin/ollama` 和独立模型缓存启动，仅监听 127.0.0.1。启动脚本不下载模型，也不注册开机服务。当前模型为 `linli-qwen3:4b`，权重和程序不随代码分发。其他机器已有本地模型时可以用 `STUDIO_LOCAL_MODEL=模型名:标签 sh scripts/local_studio.sh`。只使用已安装的本地权重，勿配置云端模型。

浏览器会检测模型是否就绪。配置云端模型后，本地润色默认关闭，可单独勾选。LangGraph 保留本地路由、工具和引用权限检查，只有已命中依据的规则问答会请求本地润色模型。输出仅允许口语替换和分句，校验失败时显示原文。评测中心的本地模型对照覆盖邻里和售后两套样本，常规回归仍完全离线。服务运行时在本目录另开终端执行以下命令更新报告。

```sh
STUDIO_LOCAL_MODEL=linli-qwen3:4b .venv/bin/python -B eval/local_answers.py
```

本机联调时，在 `ai-agent/.env` 填写 OpenAI 模型配置，该文件由 Git 忽略。
```dotenv
LLM_PROVIDER=openai
LLM_MODEL=gpt-5.6-luna
LLM_API_KEY=
```

配置好 Java 服务间凭据后，用 `.venv/bin/python src/main.py serve --port 8010` 启动。在未导出 `LLM_PROVIDER` 且上述文件已经存在时，本地服务在每轮新消息读取文件。Key 留空时可用 mock 验证 Java 链路，填入后保存，下一条新消息即使用配置的模型。进程里显式设置的 `LLM_PROVIDER` 继续走原环境变量配置。离线 demo 仍使用 mock。

验证真实模型时，在本目录运行 `.venv/bin/python -B eval/verify_live_model.py`。脚本使用当前模型配置、演示餐食和临时数据库，实际验证菜单、取消规则引用，以及人为缩短模型响应时限后的回退。输出只列出模型名、函数、业务工具、响应类型和耗时。一次完整验收最多发出三次模型请求。明确的菜单查询直接调用业务工具。规则问答优先在本地判断明确意图，首条命中唯一匹配的章节或目录标题时可省去模型选择证据。其他情况按需交给 GPT 判断。所有引用均在本地复核。仅在 OpenAI 模式下，省略 LLM_MODEL 默认使用 gpt-5.6-luna，可显式指定其他型号。

### 本机住户服务与规则导入

运营员在[管理台](../admin-web/README.md)维护小区规则。Java 校验权限和当前草稿后，使用专用索引凭据访问 `POST /internal/v1/knowledge/test`。试问复用本机编码器、切片及重排逻辑，每次只针对这一份草稿建立临时内存索引。正式检索面对全部已发布文档，排序可能不同。住户偏好在[小程序](../wechat-miniprogram/README.md)中由住户本人管理。偏好按助手、小区和住户隔离，只保留已确认的口味标签。调试台中的演示偏好与上传文件不会同步到住户端。

工作台的调用追踪、草稿检索验证和可管理的长期偏好分别参考 [Langfuse](https://github.com/langfuse/langfuse)、[Dify 的检索测试入口](https://github.com/langgenius/dify/blob/main/api/controllers/console/datasets/hit_testing.py)和 [LangMem](https://github.com/langchain-ai/langmem)。实际运行沿用本项目的存储与权限体系，无需接入这些外部平台。

在 ai-agent 目录运行 `.venv/bin/python -B scripts/local_resident.py`，配合 8080 的 IDEA 开发服务。只适用本机 `idea-app/.env.local.properties` 的简单 key=value 配置。启动脚本用 OpenSSL 导出临时的委托验证公钥，服务监听 127.0.0.1:8010。使用 .env 热更新时，请先取消终端导出的 LLM_PROVIDER，包括 mock。模型只接收白名单信号，规则原文和上传文件留在本地。

管理台进入「社区规则 → 新增规则 → 选择文件」。支持 UTF-8 TXT、Markdown、Word DOCX 和 60 页以内文字版 PDF，单文件不超过 4 MiB。扫描件需先识别文字。预览展示实际切片，可按关键词筛选。检索测试可在独立 Studio 的演示库中做，不向住户开放草稿。导入会检查当前小区的最新草稿和生效版本，章节标题与正文完全相同时提示重复。点击「填入草稿」后仍需复核、保存并发布。仅保存章节与索引，不留存上传原件。

本机启动脚本在已安装向量依赖且 .runtime/hf 下存在锁定的 BGE 快照时，启用 SQLite 向量索引。也可设置 AGENT_SQLITE_VECTORS=0 只用关键词，或显式设置为 1（缺模型时启动失败）。启用后，启动时补全已发布内容的缺失向量，后续发布时在本地生成向量。pgvector 配置独立。测试模式不会自动下载模型。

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
