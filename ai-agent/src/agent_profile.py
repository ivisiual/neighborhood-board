"""Load one assistant profile at startup. Chat text cannot select another profile."""

# 阅读路线｜为什么同一套 Python 既能订餐又能答售后政策？
# 先打开 profiles/meal_ordering/agent.yaml 和 profiles/after_sales/agent.yaml 对照 skills 与 workflows。
# 启动时 load_profile 把文件读成 Profile 对象，agentflow.build_flow 再根据它注册本助手的业务节点。
# 执行 p = load_profile("after_sales") 后，p.skills 只有 answer_policy。聊天中的文字不能临时加技能。
import re
from pathlib import Path

import yaml

# capabilities 保存程序已经实现的能力。配置文件从中选择要开放的部分，新写一个技能名不会自动产生实现。
from capabilities import ALLOWED_ACTIONS, SKILLS, WORKFLOWS
from casual_chat import CRAVINGS
from knowledge import Lexicon, default_lexicon
from turn_store import conversation_scope


# 将配置数据不完整、引用不存在等启动问题归为同一种异常，便于调用方把具体错误提示给维护者。
class ProfileError(ValueError):
    """The assistant configuration cannot be started."""


# __file__ 指向当前 Python 文件。上两级是 ai-agent 目录，再进入 profiles，因此从其他目录启动也能找到内置配置。
ROOT = Path(__file__).resolve().parents[1] / "profiles"
# 助手 ID 总长 1 至 41，首位必须是小写英文字母。它还会参与生成存储键，改名可能读不到旧数据。
ID = re.compile(r"^[a-z][a-z0-9_]{0,40}$")
# 兼容按名称引用知识包的旧配置。下面的 GENERIC_SIGNALS 是未单独配置模型信号词时的通用词表。
PACKS = {"meal_rules": ROOT / "meal_ordering" / "knowledge.yaml"}
GENERIC_SIGNALS = ("规则", "规定", "政策", "怎么", "如何", "取消", "流程", "申请")


# 一条服务边界规则包括名称、编译好的匹配模式、提示语及可以豁免该限制的技能。实际匹配在 dialogue 中。
class Limit:
    def __init__(self, name, pattern, reply, unless_skill):
        self.name, self.pattern, self.reply, self.unless_skill = name, pattern, reply, unless_skill


# Profile 把多个文件解析出的字段放在一个对象里，让别的模块可以用 profile.skills 等属性读取。
class Profile:
    def __init__(self, **fields):
        # **fields 接收任意关键字参数。更新 __dict__ 后字段成为实例属性。各字段的检查集中在下方 load_profile。
        self.__dict__.update(fields)

    # @property 让调用方通过 profile.namespace 读取计算结果。老订餐助手延用历史键，其他助手带上各自的 ID。
    @property
    def namespace(self):
        return None if self.storage == "legacy" else self.id

    # 相同小区可配置不同助手。例如售后助手用 after_sales:D001 作为知识作用域，避免不同业务的规则混在一起。
    def community_key(self, community):
        if self.storage == "legacy":
            return community
        return f"{self.id}:{community}"

    # 本地 SQLite 文件也按助手区分。旧订餐助手继续用 knowledge.sqlite3，其他助手用带 ID 的文件。
    def knowledge_path(self, directory):
        if self.storage == "legacy":
            return Path(directory) / "knowledge.sqlite3"
        return Path(directory) / f"knowledge-{self.id}.sqlite3"

    # 会话键再区分小区、住户和对话。同一用户的两个聊天窗口可以分别记住不同的追问线索。
    def scope_for(self, community, member, conversation):
        return conversation_scope(community, member, conversation, self.namespace)

    # 将配置自带的示例资料写进指定知识库，供演示入口调用。住户 Java 模式以管理后台实际发布的条目为准。
    def install_knowledge(self, store, community):
        key = self.community_key(community)
        for doc in self.documents:
            # 将一篇文章拆成标题、版本和章节列表交给索引层。only_if_new=True 遇到已有记录会保留当前状态。
            store.publish(
                key, doc["id"], int(doc.get("version", 1)), doc["title"],
                [{"section": item["section"], "text": item["text"]} for item in doc["sections"]],
                only_if_new=True,
            )


# 先尝试直接给出的目录，再尝试内置 profiles 下的名称。两者都找不到就明确报错，避免启动错助手。
def _directory(name):
    if not name:
        name = "meal_ordering"
    path = Path(name)
    if path.is_dir():
        return path.resolve()
    candidate = ROOT / name
    if candidate.is_dir():
        return candidate.resolve()
    raise ProfileError(f"找不到助手配置：{name}")


# 词表决定“哪些说法能视作相关”。缺省建空词表，builtin:meal 用订餐专用词表，否则读指定的 YAML。
def _lexicon(spec, directory):
    if spec in (None, "", "empty"):
        return Lexicon()
    if spec == "builtin:meal":
        return default_lexicon()
    path = directory / spec
    if not path.is_file():
        raise ProfileError(f"找不到词表文件：{path}")
    # safe_load 解析为普通数据。or {} 给空文件一个空字典，便于用 get 读取可选字段。
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    # aliases 统一说法，concepts 辅助比较含义，facets 检查细节有无依据，topics 描述证据应覆盖的主题。
    return Lexicon(aliases=data.get("aliases"), concepts=data.get("concepts"),
                   facets=data.get("facets"), topics=data.get("topics"))


# 校验配置里的知识文件。没有文件名可以留空，因为后面还支持从命名知识包获取资料。
def _documents(spec, directory):
    if not spec:
        return []
    path = directory / spec
    if not path.is_file():
        raise ProfileError(f"找不到知识文件：{path}")
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    # documents 必须是非空列表。外层一项对应一篇文档，内层 sections 每一项对应一个可定位的章节。
    docs = data.get("documents")
    if not isinstance(docs, list) or not docs:
        raise ProfileError(f"{path} 需要一份 documents 列表")
    cleaned = []
    for doc in docs:
        # 一篇文档要有唯一标识用途的 id、显示标题和章节内容。这一层检查字段是否齐备。
        if not isinstance(doc, dict) or not doc.get("id") or not doc.get("title") or not doc.get("sections"):
            raise ProfileError(f"{path} 中有知识条目缺少 id、title 或 sections")
        sections = []
        for item in doc["sections"]:
            # 标题或正文只有空白也会被拒绝。strip 去掉首尾空白，防止索引里出现没有实际内容的段落。
            if not isinstance(item, dict) or not str(item.get("section", "")).strip() or not str(item.get("text", "")).strip():
                raise ProfileError(f"{path} 中 {doc['id']} 有空段落")
            sections.append({"section": str(item["section"]).strip(), "text": str(item["text"]).strip()})
        # 显式组装文档字典，只传递读取端需要的字段。不写 version 时从第 1 版开始。
        cleaned.append({"id": str(doc["id"]), "title": str(doc["title"]), "version": doc.get("version", 1),
                        "sections": sections})
    return cleaned


# 在启动时检查 limits 并编译正则。能尽早定位是哪条限制写错，避免等住户发问才发现。
def _limits(items):
    limits = []
    for item in items or []:
        if not isinstance(item, dict) or not item.get("name") or not item.get("match") or not item.get("reply"):
            raise ProfileError("limits 的每一项都要有 name、match 和 reply")
        try:
            pattern = re.compile(item["match"])
        # raise ... from error 保留底层正则错误信息，外层提示指出配置中的规则名称。
        except re.error as error:
            raise ProfileError(f"限制 {item['name']} 的 match 不是有效正则") from error
        # unless_skill 表示助手拥有某项技能时跳过这条限制。先核对名称存在，避免因拼写错误一直拦截。
        unless = item.get("unless_skill")
        if unless and unless not in SKILLS:
            raise ProfileError(f"限制 {item['name']} 引用了未注册的技能：{unless}")
        limits.append(Limit(str(item["name"]), pattern, str(item["reply"]).strip(), unless))
    return tuple(limits)


# 配置入口先确定助手身份，校验可用能力，再装入知识和词表，最后组装成 Profile 对象。
def load_profile(name=None):
    directory = _directory(name)
    path = directory / "agent.yaml"
    if not path.is_file():
        raise ProfileError(f"配置目录缺少 agent.yaml：{directory}")
    # YAML 最外层应当是一组键值对。若不小心把整个文件写成列表，后续便无法按 id、skills 等名称取值。
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    if not isinstance(data, dict):
        raise ProfileError(f"{path} 的内容必须是映射")
    identifier = data.get("id")
    if not isinstance(identifier, str) or not ID.fullmatch(identifier):
        raise ProfileError(f"{path} 的 id 必须是小写字母、数字或下划线")
    # instructions 是给本地维护和运行时读取的说明文件路径。只写文件名时相对于助手目录查找。
    instructions = directory / str(data.get("instructions") or "instructions.md")
    if not instructions.is_file():
        raise ProfileError(f"找不到助手说明：{instructions}")
    instruction_text = instructions.read_text(encoding="utf-8").strip()
    if not instruction_text:
        raise ProfileError(f"助手说明是空的：{instructions}")
    # model_instructions 是独立的模型指令文本。FunctionPlanner 会读取这一项，维护说明和模型指令要分开写。
    model_instructions = data.get("model_instructions", "")
    if not isinstance(model_instructions, str) or len(model_instructions.strip()) > 2000:
        raise ProfileError("model_instructions 必须是不超过 2000 个字符的字符串")
    # 把技能清单转成元组，再逐一对照注册表。出错时一次报告所有不认识的名称。
    skills = tuple(data.get("skills") or [])
    unknown = [skill for skill in skills if skill not in SKILLS]
    if unknown:
        raise ProfileError(f"配置引用了未注册的技能：{', '.join(unknown)}")
    # casual_chat 配置按类别列出品牌和常见叫法，运行时需要从一个词查回它的原名和类别。
    chat_topics = data.get("casual_chat", {})
    if not isinstance(chat_topics, dict):
        raise ProfileError("casual_chat 需要按类别设置词表")
    chat_brands = {}
    for category, names in chat_topics.items():
        # 类别必须在 CRAVINGS 中存在，而且每个类别的值必须是列表，不能把一整串名称当成一个词。
        if category not in CRAVINGS or not isinstance(names, list):
            raise ProfileError(f"闲聊类别或词表无效：{category}")
        for name in names:
            if not isinstance(name, str) or not re.fullmatch(r"[\u3400-\u9fffA-Za-z0-9]{1,24}", name):
                raise ProfileError("闲聊词条应为 1 至 24 个汉字、字母或数字")
            # casefold 忽略大小写，因此 KFC 和 kfc 会落在同一个键上。拒绝重复，避免后写的类别覆盖前者。
            if name.casefold() in chat_brands:
                raise ProfileError(f"重复的闲聊词条：{name}")
            chat_brands[name.casefold()] = (name, category)
    # 技能是一个可调用的能力，流程会把多个技能串起来。因此先查有没有这个流程，再检查所依赖的技能。
    workflows = tuple(data.get("workflows") or [])
    unknown_flows = [item for item in workflows if item not in WORKFLOWS]
    if unknown_flows:
        raise ProfileError(f"配置引用了不存在的流程：{', '.join(unknown_flows)}")
    # 例如 meal_booking 同时需要 search_offers 和 create_draft。只有菜单查询能力时不能完整走到生成草稿。
    for flow in workflows:
        missing = [skill for skill in WORKFLOWS[flow]["requires"] if skill not in skills]
        if missing:
            raise ProfileError(f"流程 {flow} 需要技能 {'、'.join(missing)}")
    # 知识来源有简写和展开两种。字符串视作已有包名，字典可以同时指定 pack 和 documents。
    knowledge = data.get("knowledge")
    pack, documents = None, []
    if isinstance(knowledge, str):
        pack = knowledge
    elif isinstance(knowledge, dict):
        pack = knowledge.get("pack")
        documents = _documents(knowledge.get("documents"), directory)
    if pack and pack not in PACKS:
        raise ProfileError(f"配置引用了不存在的知识包：{pack}")
    # 同时配置时先合并包内文档，再接上当前目录的文档。这里仅生成文档列表，尚未写数据库。
    if pack:
        # Older profiles can keep the named pack; both forms use the same reviewed source.
        source = PACKS[pack]
        documents = _documents(source.name, source.parent) + documents
    if not pack and not documents:
        raise ProfileError(f"{path} 没有知识来源")
    # 新助手默认按名字隔离存储。仅允许原订餐助手使用 legacy，以保护已有会话和历史索引。
    storage = data.get("storage") or "namespaced"
    if storage not in ("legacy", "namespaced"):
        raise ProfileError("storage 只能是 legacy 或 namespaced")
    if storage == "legacy" and identifier != "meal_ordering":
        raise ProfileError("legacy 存储仅供 meal_ordering 兼容已有会话，其他助手请用 namespaced")
    # actions 控制前端可展示的快捷入口。未配置或为空会使用默认项，操作本身还要检查技能和住户权限。
    actions = tuple(data.get("actions") or ("rules", "contact_admin"))
    bad_actions = [item for item in actions if item not in ALLOWED_ACTIONS]
    if not actions or bad_actions:
        raise ProfileError("actions 至少要有一个已定义的快捷动作")
    # signals 决定模型规划请求能提取哪些词。builtin 转为 None，让 planner.safe_signals 使用内置订餐模式。
    signals = data.get("signals", None)
    if signals == "builtin":
        signal_terms = None
    # 配置省略 signals 时改用通用词表。显式列表则适合业务术语不同的助手，例如售后的“换货”和“取货”。
    elif signals is None:
        signal_terms = GENERIC_SIGNALS
    elif isinstance(signals, list) and all(isinstance(item, str) and item for item in signals):
        signal_terms = tuple(signals)
    else:
        raise ProfileError("signals 需要是 builtin 或词表")
    # missing_evidence 里的每个键都要能在词表里找到同名主题，否则运行时没有依据判断该用哪条提示。
    lexicon = _lexicon(data.get("lexicon"), directory)
    missing = data.get("missing_evidence", {})
    if not isinstance(missing, dict) or any(
        topic not in lexicon.topics or not isinstance(reply, str) or not reply.strip()
        for topic, reply in missing.items()
    ):
        raise ProfileError("missing_evidence 需要用已配置的主题名对应非空提示")
    # These hints help the resident verify an unanswered question. Unlike
    # retrieval topics they must never change the candidate set or tool route.
    # unanswered_hints 只负责在没有候选时给出核实建议。每项只接受 terms 和 reply，二者均不能空。
    hints = data.get("unanswered_hints", [])
    if not isinstance(hints, list) or any(
        not isinstance(hint, dict) or set(hint) != {"terms", "reply"}
        or not isinstance(hint["terms"], list) or not hint["terms"]
        or any(not isinstance(t, str) or not t.strip() for t in hint["terms"])
        or not isinstance(hint["reply"], str) or not hint["reply"].strip()
        for hint in hints
    ):
        raise ProfileError("unanswered_hints 需要非空词表 terms 和核实建议 reply")
    # 帮助类文案只认身份介绍、能力介绍和管理员联系方式这三种用途。其他话题继续由各自的技能处理。
    help_replies = data.get("help_replies", {})
    if not isinstance(help_replies, dict) or any(
        key not in {"identity", "capabilities", "admin_contact"} or not isinstance(value, str) or not value.strip()
        for key, value in help_replies.items()
    ):
        raise ProfileError("help_replies 仅接受 identity、capabilities 和 admin_contact 及对应的非空文本")
    # 缺少展示名称时回退到助手 ID。demo 是演示输入，换一批例句并不会自动训练或修改模型。
    title = str(data.get("title") or identifier)
    demo = tuple(str(item) for item in data.get("demo") or ())
    # 到这里配置已校验完成。对照 YAML 阅读构造参数即可找到字段去向，例如 actions 在对象中叫 fallback_actions。
    return Profile(
        id=identifier, title=title, directory=directory, instructions=instruction_text,
        chat_brands=chat_brands, unanswered_hints=hints,
        model_instructions=model_instructions.strip(),
        greeting=str(data.get("greeting") or f"你好，我是{title}。"),
        thanks=str(data.get("thanks") or "不客气。"),
        fallback=str(data.get("fallback") or "我只能根据已发布的资料回答。"),
        scope=str(data.get("scope") or title)[:80],
        skills=skills, workflows=workflows, lexicon=lexicon, missing_evidence=missing, help_replies=help_replies,
        signal_terms=signal_terms, pack=pack, documents=documents, storage=storage,
        fallback_actions=actions, limits=_limits(data.get("limits")), demo=demo,
    )
