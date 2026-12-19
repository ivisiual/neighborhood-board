"""Java-facing API. Only the authenticated Java gateway may supply resident identity."""

import os
import secrets
from contextlib import asynccontextmanager, closing
from pathlib import Path
from time import time
from urllib.parse import unquote_plus
from uuid import UUID, uuid4
from typing import Annotated, Literal

from fastapi import Depends, FastAPI, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.security import APIKeyHeader, HTTPAuthorizationCredentials, HTTPBearer
from starlette.concurrency import run_in_threadpool
from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from agentflow import REFERENCE_KEYS, build_flow, reply
from agenttools import DemoTools, JavaTools, ToolError, Offer, Order, Draft
from confirmation import ConfirmationStore
from delegation import DelegationVerifier
from knowledge import MAX_VERSION, KnowledgeConflict, KnowledgeStore
from planner import planner_from_env
from agent_profile import load_profile
from preferences import Preferences
from studio_documents import MAX_BYTES, preview
from turn_store import TurnConflict, TurnStore, digest

# 跟读入口｜先找 create_app 里的 turn，再回来读这些字段。小程序发给 Java 的内容会由 Java 补齐身份后转入这里。
# Annotated 让同一字段同时携带类型和限制。演示可以使用 sample 这类短编号，Java 通道要求 UUID。
UuidText = Annotated[str, StringConstraints(pattern=r"^[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}$"), Field(json_schema_extra={"format": "uuid"})]
Identifier = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9][A-Za-z0-9_.:-]{0,95}$")]
Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2000)]


# 所有请求与响应模型共用严格校验，未知字段会被拒绝，避免把未约定的内容当成业务参数。
class Body(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


# 前两个编号确定小区和住户。conversationId 把多句对话串起来，messageId 只标识其中一次发送。
class TurnIdentity(Body):
    communityId: Identifier
    memberId: Identifier
    conversationId: Identifier
    messageId: Identifier


# 一般问句走 TextTurn。文本会先去首尾空白，空串或超过 2000 个字符的内容无法进入后面的工作流。
class TextTurn(TurnIdentity):
    text: Text


# 提交结果的回查使用专门事件和草稿号。用户打字说“已经付了”仍是普通文本，不能代替这个事件。
class ResultTurn(TurnIdentity):
    event: Literal["order_result"]
    draftId: Identifier


# JavaIdentity 更严格地约束编号。下面的多继承同时复用身份约束和文本或回执两类载荷。
class JavaIdentity(TurnIdentity):
    communityId: UuidText
    memberId: UuidText
    conversationId: UuidText
    messageId: UuidText


class JavaTextTurn(JavaIdentity, TextTurn):
    pass


class JavaResultTurn(JavaIdentity, ResultTurn):
    draftId: UuidText


# 知识维护有三个层次。Section 是一节，RuleContent 是带标题的整篇内容，Document 再带上发布版本。
class Section(Body):
    section: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=160)]
    text: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=6000)]


class RuleContent(Body):
    title: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=160)]
    sections: list[Section] = Field(min_length=1, max_length=100)


class Document(RuleContent):
    version: int = Field(ge=1, le=MAX_VERSION, json_schema_extra={"format": "int64"})


# 管理员拿未发布资料试问时同时提供问题。DraftHit 中的 lexical 与 vector 用来分辨两种匹配依据。
class DraftQuery(RuleContent):
    query: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=300)]


class DraftHit(Body):
    section: str
    quote: str
    score: float
    lexical: float
    vector: float | None


class DraftResult(Body):
    vectorEnabled: bool
    hits: list[DraftHit]


# 写入索引后只回传版本与状态，管理端据此核实操作结果。ready 和 withdrawn 对应可用和已撤回。
class IndexReceipt(Body):
    version: int = Field(ge=1, le=MAX_VERSION, json_schema_extra={"format": "int64"})
    state: Literal["ready", "withdrawn"]


# 规则引用要能定位到某个版本的某一节。只有标题无法区分同一篇文章发布前后的不同内容。
class Citation(Body):
    docId: str
    version: int
    section: str
    title: str
    quote: str


# 每类气泡都带会话号和消息号，便于 Java 关联请求。规则引用列表可以为空，比如查自己的订单。
class ReplyBase(Body):
    conversationId: Identifier
    messageId: Identifier
    text: str
    citations: list[Citation]


# 住户帖子用 postId 回到原帖，和规则的 docId、version 是两套来源信息，不要混着取。
class PostReference(Body):
    postId: UuidText
    createdAt: str = Field(json_schema_extra={"format": "date-time"})
    title: str = Field(min_length=1, max_length=160)
    quote: str = Field(min_length=1, max_length=500)


# 帖子命中仍然使用 text，只在有原帖时附加 postReferences。调试时不要只看 citations 是否为空。
class TextReply(ReplyBase):
    kind: Literal["text"]
    dismissedDraftId: Identifier | None = None
    postReferences: list[PostReference] | None = Field(default=None, max_length=3)


# 需要用户补充菜名或餐次等信息时可返回 clarify，并按需附上候选菜单。
class ClarifyReply(ReplyBase):
    kind: Literal["clarify"]
    offers: list[Offer] | None = None


# sources 必须带至少一条依据。单有像规则的文字并不能构成可打开的引用。
class SourcesReply(ReplyBase):
    kind: Literal["sources"]
    citations: list[Citation] = Field(min_length=1)
    event: Literal["faq_answered"] | None = None


# offers 展示可选菜品，orders 展示已存在的本人订单，draft 展示仍需核对的报价。三类卡片字段不同。
class OffersReply(ReplyBase):
    kind: Literal["offers"]
    offers: list[Offer]
    dismissedDraftId: Identifier | None = None


class OrdersReply(ReplyBase):
    kind: Literal["orders"]
    orders: list[Order]
    dismissedDraftId: Identifier | None = None


class DraftReply(ReplyBase):
    kind: Literal["draft"]
    draft: Draft


# 兜底动作来自当前助手配置。没有找到规则依据时，还能附 faq_unanswered 供后端统计。
class FallbackReply(ReplyBase):
    kind: Literal["fallback"]
    actions: list[Literal["rules", "offers", "contact_admin", "my_orders"]] = Field(min_length=1)
    event: Literal["faq_unanswered"] | None = None


# 以 kind 选择七种结构中的一种。比如 kind 为 draft 时，FastAPI 会按 DraftReply 检查 draft 字段。
TurnOutput = Annotated[TextReply | ClarifyReply | SourcesReply | OffersReply | OrdersReply |
                       DraftReply | FallbackReply, Field(discriminator="kind")]


class ErrorResponse(Body):
    traceId: str
    code: str
    message: str


# 下面从“数据长什么样”切换到“这一轮可以做什么”。TurnContext 随请求创建，只传给本轮图内节点。
class TurnContext:
    def __init__(self, knowledge, community, tools, reserve_draft, profile):
        self.knowledge, self.community, self.tools = knowledge, community, tools
        self.reserve_draft = reserve_draft
        self.profile = profile
        self.demo = isinstance(tools, DemoTools)
        self.draft_args = None

    # 每次真正访问数据前再核对技能。这样即使某个节点被直接调用，也不会自动获得其他助手的工具。
    def _allow(self, skill):
        if skill not in self.profile.skills:
            raise ToolError(403, "SKILL_NOT_ENABLED")

    # list_rules 用于翻目录，search_rules 用于按问题选证。二者都用同一份助手与小区隔离键。
    def list_rules(self, **page):
        self._allow("answer_policy")
        return self.knowledge.list_rules(self.profile.community_key(self.community), **page)

    def search_rules(self, query):
        self._allow("answer_policy")
        return self.knowledge.search(self.profile.community_key(self.community), query)

    # 查帖子和餐食时转交给 tools。演示和 Java 可以各自实现数据来源，图只依赖以下方法的输入输出。
    def visible_posts(self, *, history=False, since=None):
        self._allow("search_posts")
        return self.tools.visible_posts(history=history, since=since)

    def offers(self, *, day=None, slot=None):
        self._allow("search_offers")
        return self.tools.offers(day=day, slot=slot)

    # 历史菜单、热门排行和当前供给共用查菜单技能，但各自调用不同接口，历史结果没有可订编号。
    def menu_history(self, day):
        self._allow("search_offers")
        return self.tools.menu_history(day)

    def meal_popularity(self, start, end, slot=None):
        self._allow("search_offers")
        return self.tools.meal_popularity(start, end, slot)

    # 草稿号可用于缩小本人订单的查询范围。身份来自创建 tools 时的委托，模型不能指定另一个住户。
    def my_orders(self, draft_id=None):
        self._allow("get_my_orders")
        return self.tools.my_orders(draft_id)

    # 生成报价需分两步。先记住供餐编号、餐次和份数，再请求 Java，保证断网重试能使用原来的选择。
    def create_draft(self, offer_id, slot, qty):
        self._allow("create_draft")
        self.draft_args = {"offer_id": offer_id, "slot": slot, "qty": qty}
        # 这个回调在 turn 创建 ctx 时绑定本轮 ticket。若记录失败会先抛异常，下一行不会发出写请求。
        self.reserve_draft(self.draft_args)
        return self.tools.create_draft(offer_id, slot, qty)


# 返回一个可供 Depends 调用的校验函数。该函数记住创建时传入的预期令牌，聊天和知识维护各用各的。
def guard(token, scheme_name):
    bearer = HTTPBearer(auto_error=False, scheme_name=scheme_name)

    def verify(auth: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)]):
        if auth is None or not secrets.compare_digest(auth.credentials.encode(), token.encode()):
            raise TurnConflict(401, "SERVICE_UNAUTHORIZED")
    return verify


# 服务凭证属于启动配置。错误提示只包含变量名，排查时不要把令牌原文复制到日志或会话记忆。
def secret(name):
    value = os.environ.get(name, "")
    if len(value.strip()) < 16:
        raise ValueError(f"Set a service credential of at least 16 characters in {name}")
    return value


# 启动阶段｜选择运行模式、绑定存储与规划器、登记路由。下面定义的 turn 到收到消息时才执行。
def create_app(*, flow_for_turn=None, profile=None):
    mode = os.environ.get("AGENT_MODE")
    # 要求显式指定模式，避免配置漏填时给真实住户返回演示菜单。
    if mode not in {"demo", "java"}:
        raise ValueError("Set AGENT_MODE explicitly to demo or java.")
    if profile is None:
        profile = load_profile(os.environ.get("AGENT_PROFILE"))
    directory = Path(os.environ.get("AGENT_DATA_DIR", Path(__file__).resolve().parents[1] / ".runtime"))
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    # 入站聊天凭证让 Java 调用 Agent，索引凭证用于管理端维护知识。Java 模式还需要反向调工具的凭证。
    token = secret("AGENT_SERVICE_TOKEN")
    index_token = os.getenv("AGENT_INDEX_TOKEN")
    if index_token and (len(index_token.strip()) < 16 or index_token == token):
        raise ValueError("AGENT_INDEX_TOKEN must be a distinct indexer credential.")
    if mode == "java":
        verifier = DelegationVerifier.from_env()
        java_url = os.environ["JAVA_BASE_URL"]
        java_token = secret("JAVA_SERVICE_TOKEN")
        if java_token == token:
            raise ValueError("Use separate inbound and outbound credentials.")
    # 会话和人工确认分别由两个存储对象管理。未指定检查点数据库时，它们写入不同的 SQLite 文件。
    checkpoint_dsn = os.getenv("AGENT_CHECKPOINT_DSN")
    turns = TurnStore(checkpoint_dsn or directory / "turns.sqlite3")
    confirmations = ConfirmationStore(checkpoint_dsn or directory / "confirm.sqlite3")
    # 知识索引单独选择后端。会话用了 PostgreSQL 并不代表知识查询也一定启用了 pgvector。
    if os.getenv("AGENT_KNOWLEDGE_BACKEND", "sqlite") == "sqlite":
        encoder = None
        # SQLite 也能按开关生成向量。启动时 backfill_published 补齐旧的已发布资料，后续发布再逐篇生成。
        if os.getenv("AGENT_SQLITE_VECTORS") == "1":
            from pgknowledge import BGEEncoder
            encoder = BGEEncoder()
        kb = KnowledgeStore(profile.knowledge_path(directory), lexicon=profile.lexicon, embedder=encoder)
        if encoder is not None:
            kb.backfill_published()
    elif os.getenv("AGENT_KNOWLEDGE_BACKEND") == "pgvector":
        from pgknowledge import PostgresKnowledgeStore
        kb = PostgresKnowledgeStore(os.environ["AGENT_KNOWLEDGE_DSN"], lexicon=profile.lexicon)
    else:
        raise ValueError("Unknown AGENT_KNOWLEDGE_BACKEND")
    # 只有 demo 在这里安装随配置提供的知识。排查住户查不到新条款时，先核对小区与后台发布状态。
    if mode == "demo":
        profile.install_knowledge(kb, "demo")
    # 外部没有提供取图函数时，启动时编译一次，后续请求拿同一张图。每次 invoke 都会重新传本轮输入。
    if flow_for_turn is None:
        graph = build_flow(planner_from_env(profile=profile), profile)

        def flow_for_turn():
            return graph

    # yield 之前是启动阶段，之后是停止阶段。即使运行中出现异常，也要释放索引与确认存储的连接。
    @asynccontextmanager
    async def lifespan(app):
        try:
            yield
        finally:
            kb.close()
            confirmations.close()

    app = FastAPI(title="邻里集 AI Agent", version="1.0.0", lifespan=lifespan,
                  responses={code: {"model": ErrorResponse} for code in (401, 403, 404, 409, 410, 422, 429, 502, 503, 504)})

    # 将两类业务异常映射为统一的 HTTP 返回。并发占用和限流会提供不同的 Retry-After 等待秒数。
    @app.exception_handler(TurnConflict)
    @app.exception_handler(ToolError)
    def service_error(request: Request, exc):
        headers = {"Retry-After": "2"} if exc.code == "TURN_IN_PROGRESS" else {}
        if exc.status == 429:
            headers["Retry-After"] = str(60 - int(time()) % 60 if isinstance(exc, TurnConflict) else 60)
        data = {"traceId": uuid4().hex, "code": exc.code, "message": "请求未完成，请根据错误码处理。"}
        if exc.status >= 500:
            data["message"] = (
                "这会儿没能连上订单服务，可从餐食详情手动预订或稍后查询。"
                if isinstance(exc, ToolError)
                else "业务服务暂不可用，可从餐食详情手动预订或稍后查询。"
            )
        return JSONResponse(data, status_code=exc.status, headers=headers)

    # 请求形状错误统一返回 422。这里没有把可能含住户输入的原始校验详情直接回传。
    @app.exception_handler(RequestValidationError)
    def invalid(request, exc):
        return JSONResponse({"traceId": uuid4().hex, "code": "INVALID_INPUT", "message": "请求字段不符合接口约定。"}, status_code=422)

    # 健康检查只报告进程、模式和助手，不能凭它推断模型、Java 工具或已发布索引都可用。
    @app.get("/healthz")
    def health():
        return {"status": "ok", "mode": mode, "profile": profile.id}

    # 同一路径在启动时选定请求模型。Java 模式额外读取 X-Delegation-Token，demo 不使用真实住户委托。
    turn_input = JavaTextTurn | JavaResultTurn if mode == "java" else TextTurn | ResultTurn
    actor_header = APIKeyHeader(name="X-Delegation-Token", scheme_name="ActorDelegation", auto_error=False)

    # 住户回合入口｜先由 Depends 检查调用服务，再在函数体内检查是谁委托、代表哪个小区和会话。
    @app.post("/internal/v1/turns", dependencies=[Depends(guard(token, "AgentServiceBearer"))],
              response_model=TurnOutput, response_model_exclude_none=True)
    def turn(body: turn_input, x_delegation_token: str | None = Depends(actor_header if mode == "java" else lambda: None)):
        if mode == "demo" and (body.communityId, body.memberId) != ("demo", "resident"):
            raise TurnConflict(403, "DEMO_SCOPE_ONLY")
        if mode == "java":
            verifier.verify(x_delegation_token, body.communityId, body.memberId, body.conversationId)
        # scope 标识会话，message 标识消息。组合后的 key 用作 Java 写操作幂等键，同一条消息重试会得到同一个键。
        scope = profile.scope_for(body.communityId, body.memberId, body.conversationId)
        message = digest(body.messageId)
        key = digest(scope, message)
        tools = (DemoTools(scope, key, db_path=directory / "demo.sqlite3") if mode == "demo"
                 else JavaTools(java_url, java_token, x_delegation_token, key))
        # 另算内容摘要用于发现“旧消息号搭配新内容”。把事件类型也算进去，避免把回执和文字当成同一件事。
        payload = digest("message", body.text, "") if isinstance(body, TextTurn) else digest("order_result", "", body.draftId)
        # begin 在短事务中取得处理权和处理前的记忆。拿到 ticket 后再查网络，避免等待模型期间持有数据库事务。
        ticket = turns.begin(body.communityId, body.memberId, body.conversationId, message, payload,
                             namespace=profile.namespace)
        ctx = TurnContext(kb, body.communityId, tools, lambda args: turns.reserve_draft(ticket, args), profile)
        try:
            # 开启本地润色后给上下文挂上 generate。规则依据仍由检索与复核决定，润色只负责表达。
            if os.environ.get("AGENT_LOCAL_PHRASING") == "1":
                from grounded_answer import generator
                ctx.generate = generator(profile, {})
            # 只有查菜单的助手才创建饮食偏好对象。它的键不含会话号，写入时还会判断这是不是重试。
            ctx.preferences = (Preferences(turns, profile, body.communityId, body.memberId, ticket.replay)
                               if "search_offers" in profile.skills else None)
            memory = ticket.memory
            # 分支一。之前已登记过草稿参数，本轮复用原参数和原请求键恢复报价，避免重新理解同一句话选到别的菜。
            if ticket.draft_args:
                card = ctx.create_draft(**ticket.draft_args)
                memory = {"draftId": card["draftId"]}
                answer = reply("draft", "请在小程序确认卡上核对报价后提交。", draft=card)
            # 分支二。收到 order_result 时，先查这份草稿是否由当前会话生成，再问 Java 对应订单是否存在。
            elif isinstance(body, ResultTurn):
                if not turns.owns_draft(scope, body.draftId):
                    raise TurnConflict(404, "DRAFT_NOT_FOUND")
                orders = ctx.my_orders(body.draftId)
                # 只有查到订单才允许确认图从 waiting 往后走。回执没有授权 Agent 代替住户创建正式订单。
                confirmations.observed(scope, body.draftId, bool(orders))
                answer = reply("orders", "已查到本人订单。" if orders else "尚未查到该草稿的订单。", orders=orders)
            else:
                # 分支三。普通问题从这里进入 agentflow。可以观察 text、memory 和返回的 reply，避免打印含凭证的 ctx。
                result = flow_for_turn().invoke({"text": body.text, "memory": memory, "context": ctx})
                memory, answer = result["memory"], result["reply"]
            # 生成草稿后登记等待状态。wait 保存检查点并返回，HTTP 请求不会一直挂着等待用户按按钮。
            if answer["kind"] == "draft":
                confirmations.wait(scope, answer["draft"]["draftId"])
            community_key = profile.community_key(body.communityId)
            # 最后再看所有规则引用是否有效。若管理员此时已撤回或更新资料，撤掉旧答案和上轮指代，提示用户重查。
            if answer["citations"] and not kb.valid(community_key, answer["citations"]):
                answer = reply("fallback", "这条规则刚刚更新，请重新查询或联系管理员。", event="faq_unanswered")
                memory = {key: value for key, value in memory.items() if key not in REFERENCE_KEYS}
            if answer["kind"] == "fallback":
                answer["actions"] = list(profile.fallback_actions)
            # 把会话进度、草稿关联和偏好变更一起提交。响应携带原始消息编号，方便调用方把结果放回正确的气泡。
            turns.finish(ticket, memory, ctx.draft_args, preferences=ctx.preferences)
            return {"conversationId": body.conversationId, "messageId": body.messageId, **answer}
        # 中途失败只释放属于本次 ticket 的处理权。异常继续向上交给统一处理逻辑，不能伪装成正常回答。
        except BaseException:
            turns.release(ticket)
            raise

    # 以下是另一套入口。没有配置独立索引凭证时不注册这些路径，普通聊天令牌不能用来发布规则。
    if index_token:
        knowledge_id = Identifier if mode == "demo" else UUID
        index_auth = [Depends(guard(index_token, "IndexBearer"))]

        # 文件预览按块累计字节，超限即停。解析在工作线程完成，返回章节和切片供核对，此时还没写入正式索引。
        @app.post("/internal/v1/knowledge/preview", dependencies=index_auth)
        async def preview_file(request: Request):
            if request.headers.get("content-type") != "application/octet-stream":
                raise TurnConflict(415, "INVALID_DOCUMENT_TYPE")
            name = unquote_plus(request.headers.get("x-document-name", ""))
            data = bytearray()
            async for block in request.stream():
                if len(data) + len(block) > MAX_BYTES:
                    raise TurnConflict(413, "DOCUMENT_TOO_LARGE")
                data.extend(block)
            try:
                parsed = await run_in_threadpool(preview, name, bytes(data))
            except ValueError:
                raise TurnConflict(422, "INVALID_DOCUMENT") from None
            return {"title": parsed["title"], "sections": parsed["sections"],
                    "chunks": [{"section": heading, "text": text} for heading, text in parsed["chunks"]],
                    "vectorEnabled": kb.embedder is not None}

        # 草稿试问在一次性内存库里建索引并打分，退出 with 后关闭。即使正式库用 PostgreSQL，这里也独立运行。
        @app.post("/internal/v1/knowledge/test", dependencies=index_auth, response_model=DraftResult)
        def test_draft(body: DraftQuery):
            if sum(len(s.text) for s in body.sections) > 100_000:
                raise TurnConflict(422, "DOCUMENT_TOO_LARGE")
            # Only reuse the local encoder and ranking rules. A draft never reads
            # or mutates the community index and never reaches a planning model.
            with closing(KnowledgeStore(":memory:", profile.lexicon, embedder=kb.embedder)) as sandbox:
                sandbox.publish("draft", "preview", 1, body.title, [s.model_dump() for s in body.sections])
                hits = sandbox.ranked("draft", body.query)
            return {"vectorEnabled": kb.embedder is not None,
                    "hits": [{"section": hit["citation"]["section"], "quote": hit["citation"]["quote"],
                              "score": hit["score"], "lexical": hit["lexical"], "vector": hit["vector"]}
                             for hit in hits]}

        # 管理端真正发布时要提供小区、文档 ID 与版本。知识层拒绝版本冲突，再由此处转成 HTTP 409。
        @app.put("/internal/v1/knowledge/{community}/{doc_id}", dependencies=index_auth, response_model=IndexReceipt)
        def publish(community: knowledge_id, doc_id: knowledge_id, body: Document):
            try:
                return kb.publish(profile.community_key(str(community)), str(doc_id), body.version, body.title,
                                  [s.model_dump() for s in body.sections])
            except KnowledgeConflict:
                raise TurnConflict(409, "KNOWLEDGE_VERSION_CONFLICT")

        # 撤回同样携带版本，过期请求不能让已更新的文档倒退。具体状态变更见知识存储的 withdraw。
        @app.delete("/internal/v1/knowledge/{community}/{doc_id}", dependencies=index_auth, response_model=IndexReceipt)
        def withdraw(community: knowledge_id, doc_id: knowledge_id,
                     version: Annotated[int, Query(ge=1, le=MAX_VERSION, json_schema_extra={"format": "int64"})]):
            try:
                return kb.withdraw(profile.community_key(str(community)), str(doc_id), version)
            except KnowledgeConflict:
                raise TurnConflict(409, "KNOWLEDGE_VERSION_CONFLICT")

    # Java 模式补全 OpenAPI 说明。把两种凭证放在同一个安全对象中，表示调用时需要同时提供。
    if mode == "java":
        generate_openapi = app.openapi

        def java_openapi():
            schema = generate_openapi()
            # FastAPI lists independent security dependencies as alternatives.
            # Both credentials are mandatory on this endpoint.
            schema["paths"]["/internal/v1/turns"]["post"]["security"] = [
                {"AgentServiceBearer": [], "ActorDelegation": []}
            ]
            return schema

        app.openapi = java_openapi

    return app
