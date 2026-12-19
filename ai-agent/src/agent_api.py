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

UuidText = Annotated[str, StringConstraints(pattern=r"^[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}$"), Field(json_schema_extra={"format": "uuid"})]
Identifier = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9][A-Za-z0-9_.:-]{0,95}$")]
Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2000)]


class Body(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class TurnIdentity(Body):
    communityId: Identifier
    memberId: Identifier
    conversationId: Identifier
    messageId: Identifier


class TextTurn(TurnIdentity):
    text: Text


class ResultTurn(TurnIdentity):
    event: Literal["order_result"]
    draftId: Identifier


class JavaIdentity(TurnIdentity):
    communityId: UuidText
    memberId: UuidText
    conversationId: UuidText
    messageId: UuidText


class JavaTextTurn(JavaIdentity, TextTurn):
    pass


class JavaResultTurn(JavaIdentity, ResultTurn):
    draftId: UuidText


class Section(Body):
    section: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=160)]
    text: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=6000)]


class RuleContent(Body):
    title: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=160)]
    sections: list[Section] = Field(min_length=1, max_length=100)


class Document(RuleContent):
    version: int = Field(ge=1, le=MAX_VERSION, json_schema_extra={"format": "int64"})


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


class IndexReceipt(Body):
    version: int = Field(ge=1, le=MAX_VERSION, json_schema_extra={"format": "int64"})
    state: Literal["ready", "withdrawn"]


class Citation(Body):
    docId: str
    version: int
    section: str
    title: str
    quote: str


class ReplyBase(Body):
    conversationId: Identifier
    messageId: Identifier
    text: str
    citations: list[Citation]


class PostReference(Body):
    postId: UuidText
    createdAt: str = Field(json_schema_extra={"format": "date-time"})
    title: str = Field(min_length=1, max_length=160)
    quote: str = Field(min_length=1, max_length=500)


class TextReply(ReplyBase):
    kind: Literal["text"]
    postReferences: list[PostReference] | None = Field(default=None, max_length=3)


class ClarifyReply(ReplyBase):
    kind: Literal["clarify"]
    offers: list[Offer] | None = None


class SourcesReply(ReplyBase):
    kind: Literal["sources"]
    citations: list[Citation] = Field(min_length=1)
    event: Literal["faq_answered"] | None = None


class OffersReply(ReplyBase):
    kind: Literal["offers"]
    offers: list[Offer]


class OrdersReply(ReplyBase):
    kind: Literal["orders"]
    orders: list[Order]


class DraftReply(ReplyBase):
    kind: Literal["draft"]
    draft: Draft


class FallbackReply(ReplyBase):
    kind: Literal["fallback"]
    actions: list[Literal["rules", "offers", "contact_admin", "my_orders"]] = Field(min_length=1)
    event: Literal["faq_unanswered"] | None = None


TurnOutput = Annotated[TextReply | ClarifyReply | SourcesReply | OffersReply | OrdersReply |
                       DraftReply | FallbackReply, Field(discriminator="kind")]


class ErrorResponse(Body):
    traceId: str
    code: str
    message: str


class TurnContext:
    def __init__(self, knowledge, community, tools, reserve_draft, profile):
        self.knowledge, self.community, self.tools = knowledge, community, tools
        self.reserve_draft = reserve_draft
        self.profile = profile
        self.demo = isinstance(tools, DemoTools)
        self.draft_args = None

    def _allow(self, skill):
        if skill not in self.profile.skills:
            raise ToolError(403, "SKILL_NOT_ENABLED")

    def list_rules(self, **page):
        self._allow("answer_policy")
        return self.knowledge.list_rules(self.profile.community_key(self.community), **page)

    def search_rules(self, query):
        self._allow("answer_policy")
        return self.knowledge.search(self.profile.community_key(self.community), query)

    def visible_posts(self, *, history=False, since=None):
        self._allow("search_posts")
        return self.tools.visible_posts(history=history, since=since)

    def offers(self, *, day=None, slot=None):
        self._allow("search_offers")
        return self.tools.offers(day=day, slot=slot)

    def menu_history(self, day):
        self._allow("search_offers")
        return self.tools.menu_history(day)

    def meal_popularity(self, start, end, slot=None):
        self._allow("search_offers")
        return self.tools.meal_popularity(start, end, slot)

    def my_orders(self, draft_id=None):
        self._allow("get_my_orders")
        return self.tools.my_orders(draft_id)

    def create_draft(self, offer_id, slot, qty):
        self._allow("create_draft")
        self.draft_args = {"offer_id": offer_id, "slot": slot, "qty": qty}
        self.reserve_draft(self.draft_args)
        return self.tools.create_draft(offer_id, slot, qty)


def guard(token, scheme_name):
    bearer = HTTPBearer(auto_error=False, scheme_name=scheme_name)

    def verify(auth: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)]):
        if auth is None or not secrets.compare_digest(auth.credentials.encode(), token.encode()):
            raise TurnConflict(401, "SERVICE_UNAUTHORIZED")
    return verify


def secret(name):
    value = os.environ.get(name, "")
    if len(value.strip()) < 16:
        raise ValueError(f"Set a service credential of at least 16 characters in {name}")
    return value


def create_app(*, flow_for_turn=None, profile=None):
    mode = os.environ.get("AGENT_MODE")
    if mode not in {"demo", "java"}:
        raise ValueError("Set AGENT_MODE explicitly to demo or java.")
    if profile is None:
        profile = load_profile(os.environ.get("AGENT_PROFILE"))
    directory = Path(os.environ.get("AGENT_DATA_DIR", Path(__file__).resolve().parents[1] / ".runtime"))
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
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
    checkpoint_dsn = os.getenv("AGENT_CHECKPOINT_DSN")
    turns = TurnStore(checkpoint_dsn or directory / "turns.sqlite3")
    confirmations = ConfirmationStore(checkpoint_dsn or directory / "confirm.sqlite3")
    if os.getenv("AGENT_KNOWLEDGE_BACKEND", "sqlite") == "sqlite":
        encoder = None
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
    if mode == "demo":
        profile.install_knowledge(kb, "demo")
    if flow_for_turn is None:
        graph = build_flow(planner_from_env(profile=profile), profile)

        def flow_for_turn():
            return graph

    @asynccontextmanager
    async def lifespan(app):
        try:
            yield
        finally:
            kb.close()
            confirmations.close()

    app = FastAPI(title="邻里集 AI Agent", version="1.0.0", lifespan=lifespan,
                  responses={code: {"model": ErrorResponse} for code in (401, 403, 404, 409, 410, 422, 429, 502, 503, 504)})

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

    @app.exception_handler(RequestValidationError)
    def invalid(request, exc):
        return JSONResponse({"traceId": uuid4().hex, "code": "INVALID_INPUT", "message": "请求字段不符合接口约定。"}, status_code=422)

    @app.get("/healthz")
    def health():
        return {"status": "ok", "mode": mode, "profile": profile.id}

    turn_input = JavaTextTurn | JavaResultTurn if mode == "java" else TextTurn | ResultTurn
    actor_header = APIKeyHeader(name="X-Delegation-Token", scheme_name="ActorDelegation", auto_error=False)

    @app.post("/internal/v1/turns", dependencies=[Depends(guard(token, "AgentServiceBearer"))],
              response_model=TurnOutput, response_model_exclude_none=True)
    def turn(body: turn_input, x_delegation_token: str | None = Depends(actor_header if mode == "java" else lambda: None)):
        if mode == "demo" and (body.communityId, body.memberId) != ("demo", "resident"):
            raise TurnConflict(403, "DEMO_SCOPE_ONLY")
        if mode == "java":
            verifier.verify(x_delegation_token, body.communityId, body.memberId, body.conversationId)
        scope = profile.scope_for(body.communityId, body.memberId, body.conversationId)
        message = digest(body.messageId)
        key = digest(scope, message)
        tools = (DemoTools(scope, key, db_path=directory / "demo.sqlite3") if mode == "demo"
                 else JavaTools(java_url, java_token, x_delegation_token, key))
        payload = digest("message", body.text, "") if isinstance(body, TextTurn) else digest("order_result", "", body.draftId)
        ticket = turns.begin(body.communityId, body.memberId, body.conversationId, message, payload,
                             namespace=profile.namespace)
        ctx = TurnContext(kb, body.communityId, tools, lambda args: turns.reserve_draft(ticket, args), profile)
        try:
            if os.environ.get("AGENT_LOCAL_PHRASING") == "1":
                from grounded_answer import generator
                ctx.generate = generator(profile, {})
            ctx.preferences = (Preferences(turns, profile, body.communityId, body.memberId, ticket.replay)
                               if "search_offers" in profile.skills else None)
            memory = ticket.memory
            if ticket.draft_args:
                card = ctx.create_draft(**ticket.draft_args)
                memory = {"draftId": card["draftId"]}
                answer = reply("draft", "请在小程序确认卡上核对报价后提交。", draft=card)
            elif isinstance(body, ResultTurn):
                if not turns.owns_draft(scope, body.draftId):
                    raise TurnConflict(404, "DRAFT_NOT_FOUND")
                orders = ctx.my_orders(body.draftId)
                confirmations.observed(scope, body.draftId, bool(orders))
                answer = reply("orders", "已查到本人订单。" if orders else "尚未查到该草稿的订单。", orders=orders)
            else:
                result = flow_for_turn().invoke({"text": body.text, "memory": memory, "context": ctx})
                memory, answer = result["memory"], result["reply"]
            if answer["kind"] == "draft":
                confirmations.wait(scope, answer["draft"]["draftId"])
            community_key = profile.community_key(body.communityId)
            if answer["citations"] and not kb.valid(community_key, answer["citations"]):
                answer = reply("fallback", "这条规则刚刚更新，请重新查询或联系管理员。", event="faq_unanswered")
                memory = {key: value for key, value in memory.items() if key not in REFERENCE_KEYS}
            if answer["kind"] == "fallback":
                answer["actions"] = list(profile.fallback_actions)
            turns.finish(ticket, memory, ctx.draft_args, preferences=ctx.preferences)
            return {"conversationId": body.conversationId, "messageId": body.messageId, **answer}
        except BaseException:
            turns.release(ticket)
            raise

    if index_token:
        knowledge_id = Identifier if mode == "demo" else UUID
        index_auth = [Depends(guard(index_token, "IndexBearer"))]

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

        @app.put("/internal/v1/knowledge/{community}/{doc_id}", dependencies=index_auth, response_model=IndexReceipt)
        def publish(community: knowledge_id, doc_id: knowledge_id, body: Document):
            try:
                return kb.publish(profile.community_key(str(community)), str(doc_id), body.version, body.title,
                                  [s.model_dump() for s in body.sections])
            except KnowledgeConflict:
                raise TurnConflict(409, "KNOWLEDGE_VERSION_CONFLICT")

        @app.delete("/internal/v1/knowledge/{community}/{doc_id}", dependencies=index_auth, response_model=IndexReceipt)
        def withdraw(community: knowledge_id, doc_id: knowledge_id,
                     version: Annotated[int, Query(ge=1, le=MAX_VERSION, json_schema_extra={"format": "int64"})]):
            try:
                return kb.withdraw(profile.community_key(str(community)), str(doc_id), version)
            except KnowledgeConflict:
                raise TurnConflict(409, "KNOWLEDGE_VERSION_CONFLICT")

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
