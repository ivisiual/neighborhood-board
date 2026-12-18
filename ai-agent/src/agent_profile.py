"""Load one assistant profile at startup. Chat text cannot select another profile."""

import re
from pathlib import Path

import yaml

from capabilities import ALLOWED_ACTIONS, SKILLS, WORKFLOWS
from casual_chat import CRAVINGS
from knowledge import Lexicon, default_lexicon
from turn_store import conversation_scope


class ProfileError(ValueError):
    """The assistant configuration cannot be started."""


ROOT = Path(__file__).resolve().parents[1] / "profiles"
ID = re.compile(r"^[a-z][a-z0-9_]{0,40}$")
PACKS = {"meal_rules": ROOT / "meal_ordering" / "knowledge.yaml"}
GENERIC_SIGNALS = ("规则", "规定", "政策", "怎么", "如何", "取消", "流程", "申请")


class Limit:
    def __init__(self, name, pattern, reply, unless_skill):
        self.name, self.pattern, self.reply, self.unless_skill = name, pattern, reply, unless_skill


class Profile:
    def __init__(self, **fields):
        self.__dict__.update(fields)

    @property
    def namespace(self):
        return None if self.storage == "legacy" else self.id

    def community_key(self, community):
        if self.storage == "legacy":
            return community
        return f"{self.id}:{community}"

    def knowledge_path(self, directory):
        if self.storage == "legacy":
            return Path(directory) / "knowledge.sqlite3"
        return Path(directory) / f"knowledge-{self.id}.sqlite3"

    def scope_for(self, community, member, conversation):
        return conversation_scope(community, member, conversation, self.namespace)

    def install_knowledge(self, store, community):
        key = self.community_key(community)
        for doc in self.documents:
            store.publish(
                key, doc["id"], int(doc.get("version", 1)), doc["title"],
                [{"section": item["section"], "text": item["text"]} for item in doc["sections"]],
                only_if_new=True,
            )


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


def _lexicon(spec, directory):
    if spec in (None, "", "empty"):
        return Lexicon()
    if spec == "builtin:meal":
        return default_lexicon()
    path = directory / spec
    if not path.is_file():
        raise ProfileError(f"找不到词表文件：{path}")
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    return Lexicon(aliases=data.get("aliases"), concepts=data.get("concepts"),
                   facets=data.get("facets"), topics=data.get("topics"))


def _documents(spec, directory):
    if not spec:
        return []
    path = directory / spec
    if not path.is_file():
        raise ProfileError(f"找不到知识文件：{path}")
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    docs = data.get("documents")
    if not isinstance(docs, list) or not docs:
        raise ProfileError(f"{path} 需要一份 documents 列表")
    cleaned = []
    for doc in docs:
        if not isinstance(doc, dict) or not doc.get("id") or not doc.get("title") or not doc.get("sections"):
            raise ProfileError(f"{path} 中有知识条目缺少 id、title 或 sections")
        sections = []
        for item in doc["sections"]:
            if not isinstance(item, dict) or not str(item.get("section", "")).strip() or not str(item.get("text", "")).strip():
                raise ProfileError(f"{path} 中 {doc['id']} 有空段落")
            sections.append({"section": str(item["section"]).strip(), "text": str(item["text"]).strip()})
        cleaned.append({"id": str(doc["id"]), "title": str(doc["title"]), "version": doc.get("version", 1),
                        "sections": sections})
    return cleaned


def _limits(items):
    limits = []
    for item in items or []:
        if not isinstance(item, dict) or not item.get("name") or not item.get("match") or not item.get("reply"):
            raise ProfileError("limits 的每一项都要有 name、match 和 reply")
        try:
            pattern = re.compile(item["match"])
        except re.error as error:
            raise ProfileError(f"限制 {item['name']} 的 match 不是有效正则") from error
        unless = item.get("unless_skill")
        if unless and unless not in SKILLS:
            raise ProfileError(f"限制 {item['name']} 引用了未注册的技能：{unless}")
        limits.append(Limit(str(item["name"]), pattern, str(item["reply"]).strip(), unless))
    return tuple(limits)


def load_profile(name=None):
    directory = _directory(name)
    path = directory / "agent.yaml"
    if not path.is_file():
        raise ProfileError(f"配置目录缺少 agent.yaml：{directory}")
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    if not isinstance(data, dict):
        raise ProfileError(f"{path} 的内容必须是映射")
    identifier = data.get("id")
    if not isinstance(identifier, str) or not ID.fullmatch(identifier):
        raise ProfileError(f"{path} 的 id 必须是小写字母、数字或下划线")
    instructions = directory / str(data.get("instructions") or "instructions.md")
    if not instructions.is_file():
        raise ProfileError(f"找不到助手说明：{instructions}")
    instruction_text = instructions.read_text(encoding="utf-8").strip()
    if not instruction_text:
        raise ProfileError(f"助手说明是空的：{instructions}")
    model_instructions = data.get("model_instructions", "")
    if not isinstance(model_instructions, str) or len(model_instructions.strip()) > 2000:
        raise ProfileError("model_instructions 必须是不超过 2000 个字符的字符串")
    skills = tuple(data.get("skills") or [])
    unknown = [skill for skill in skills if skill not in SKILLS]
    if unknown:
        raise ProfileError(f"配置引用了未注册的技能：{', '.join(unknown)}")
    chat_topics = data.get("casual_chat", {})
    if not isinstance(chat_topics, dict):
        raise ProfileError("casual_chat 需要按类别设置词表")
    chat_brands = {}
    for category, names in chat_topics.items():
        if category not in CRAVINGS or not isinstance(names, list):
            raise ProfileError(f"闲聊类别或词表无效：{category}")
        for name in names:
            if not isinstance(name, str) or not re.fullmatch(r"[\u3400-\u9fffA-Za-z0-9]{1,24}", name):
                raise ProfileError("闲聊词条应为 1 至 24 个汉字、字母或数字")
            if name.casefold() in chat_brands:
                raise ProfileError(f"重复的闲聊词条：{name}")
            chat_brands[name.casefold()] = (name, category)
    workflows = tuple(data.get("workflows") or [])
    unknown_flows = [item for item in workflows if item not in WORKFLOWS]
    if unknown_flows:
        raise ProfileError(f"配置引用了不存在的流程：{', '.join(unknown_flows)}")
    for flow in workflows:
        missing = [skill for skill in WORKFLOWS[flow]["requires"] if skill not in skills]
        if missing:
            raise ProfileError(f"流程 {flow} 需要技能 {'、'.join(missing)}")
    knowledge = data.get("knowledge")
    pack, documents = None, []
    if isinstance(knowledge, str):
        pack = knowledge
    elif isinstance(knowledge, dict):
        pack = knowledge.get("pack")
        documents = _documents(knowledge.get("documents"), directory)
    if pack and pack not in PACKS:
        raise ProfileError(f"配置引用了不存在的知识包：{pack}")
    if pack:
        # Older profiles can keep the named pack; both forms use the same reviewed source.
        source = PACKS[pack]
        documents = _documents(source.name, source.parent) + documents
    if not pack and not documents:
        raise ProfileError(f"{path} 没有知识来源")
    storage = data.get("storage") or "namespaced"
    if storage not in ("legacy", "namespaced"):
        raise ProfileError("storage 只能是 legacy 或 namespaced")
    if storage == "legacy" and identifier != "meal_ordering":
        raise ProfileError("legacy 存储仅供 meal_ordering 兼容已有会话，其他助手请用 namespaced")
    actions = tuple(data.get("actions") or ("rules", "contact_admin"))
    bad_actions = [item for item in actions if item not in ALLOWED_ACTIONS]
    if not actions or bad_actions:
        raise ProfileError("actions 至少要有一个已定义的快捷动作")
    signals = data.get("signals", None)
    if signals == "builtin":
        signal_terms = None
    elif signals is None:
        signal_terms = GENERIC_SIGNALS
    elif isinstance(signals, list) and all(isinstance(item, str) and item for item in signals):
        signal_terms = tuple(signals)
    else:
        raise ProfileError("signals 需要是 builtin 或词表")
    lexicon = _lexicon(data.get("lexicon"), directory)
    missing = data.get("missing_evidence", {})
    if not isinstance(missing, dict) or any(
        topic not in lexicon.topics or not isinstance(reply, str) or not reply.strip()
        for topic, reply in missing.items()
    ):
        raise ProfileError("missing_evidence 需要用已配置的主题名对应非空提示")
    # These hints help the resident verify an unanswered question. Unlike
    # retrieval topics they must never change the candidate set or tool route.
    hints = data.get("unanswered_hints", [])
    if not isinstance(hints, list) or any(
        not isinstance(hint, dict) or set(hint) != {"terms", "reply"}
        or not isinstance(hint["terms"], list) or not hint["terms"]
        or any(not isinstance(t, str) or not t.strip() for t in hint["terms"])
        or not isinstance(hint["reply"], str) or not hint["reply"].strip()
        for hint in hints
    ):
        raise ProfileError("unanswered_hints 需要非空词表 terms 和核实建议 reply")
    help_replies = data.get("help_replies", {})
    if not isinstance(help_replies, dict) or any(
        key not in {"identity", "capabilities", "admin_contact"} or not isinstance(value, str) or not value.strip()
        for key, value in help_replies.items()
    ):
        raise ProfileError("help_replies 仅接受 identity、capabilities 和 admin_contact 及对应的非空文本")
    title = str(data.get("title") or identifier)
    demo = tuple(str(item) for item in data.get("demo") or ())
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
