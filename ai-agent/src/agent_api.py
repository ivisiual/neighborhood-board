"""Java-facing API. Only the authenticated Java gateway may supply resident identity."""

import os
import secrets
from pathlib import Path
from uuid import uuid4
from contextlib import asynccontextmanager
import re
from typing import Annotated, Literal

from fastapi import Depends, FastAPI, Header, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

from agentflow import build_flow, reply
from agenttools import DemoTools, JavaTools, ToolError, Offer, Order, Draft
from confirmation import ConfirmationStore
from knowledge import KnowledgeStore, seed_demo
from planner import planner_from_env
from turn_store import TurnConflict, TurnStore, digest

Identifier = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9][A-Za-z0-9_.:-]{0,95}$")]
ShortText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]
Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2000)]


class Body(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class TurnInput(Body):
    communityId: Identifier
    memberId: Identifier
    conversationId: Identifier
    messageId: Identifier
    event: Literal["message", "order_result"] = "message"
    text: Text | None = None
    draftId: Identifier | None = None

    @model_validator(mode="after")
    def check_event(self):
        if ((self.event == "message") != (self.text is not None)
                or (self.event == "message" and self.draftId is not None)):
            raise ValueError("Only a message event carries text.")
        return self


class Section(Body):
    section: ShortText
    text: Text


class Document(Body):
    version: int = Field(ge=1)
    title: ShortText
    sections: list[Section] = Field(min_length=1, max_length=80)


class Citation(Body):
    docId: str
    version: int
    section: str
    title: str
    quote: str


class TurnOutput(Body):
    conversationId: Identifier
    messageId: Identifier
    kind: Literal["text", "clarify", "sources", "offers", "orders", "draft", "fallback"]
    text: str
    citations: list[Citation]
    offers: list[Offer] | None = None
    orders: list[Order] | None = None
    draft: Draft | None = None
    actions: list[Literal["view_rules", "browse_offers", "contact_admin", "my_orders"]] | None = None
    event: Literal["faq_answered", "faq_unanswered"] | None = None


class ErrorResponse(Body):
    traceId: str
    code: str
    message: str
    actions: list[str] | None = None


class TurnContext:
    def __init__(self, knowledge, community, tools, reserve_draft):
        self.knowledge, self.community, self.tools = knowledge, community, tools
        self.reserve_draft = reserve_draft
        self.draft_args = None

    def search_rules(self, query):
        return self.knowledge.search(self.community, query)

    def offers(self):
        return self.tools.offers()

    def my_orders(self, draft_id=None):
        return self.tools.my_orders(draft_id)

    def create_draft(self, offer_id, slot, qty):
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


def create_app():
    mode = os.environ.get("AGENT_MODE")
    if mode not in {"demo", "java"}:
        raise ValueError("Set AGENT_MODE explicitly to demo or java.")
    directory = Path(os.environ.get("AGENT_DATA_DIR", Path(__file__).resolve().parents[1] / ".runtime"))
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    token = secret("AGENT_SERVICE_TOKEN")
    index_token = os.getenv("AGENT_INDEX_TOKEN")
    if index_token and (len(index_token.strip()) < 16 or index_token == token):
        raise ValueError("AGENT_INDEX_TOKEN must be a distinct indexer credential.")
    if mode == "java":
        java_url = os.environ["JAVA_BASE_URL"]
        java_token = secret("JAVA_SERVICE_TOKEN")
        if java_token == token:
            raise ValueError("Use separate inbound and outbound credentials.")
    checkpoint_dsn = os.getenv("AGENT_CHECKPOINT_DSN")
    turns = TurnStore(checkpoint_dsn or directory / "turns.sqlite3")
    confirmations = ConfirmationStore(checkpoint_dsn or directory / "confirm.sqlite3")
    if os.getenv("AGENT_KNOWLEDGE_BACKEND", "sqlite") == "sqlite":
        kb = KnowledgeStore(directory / "knowledge.sqlite3")
    elif os.getenv("AGENT_KNOWLEDGE_BACKEND") == "pgvector":
        from pgknowledge import PostgresKnowledgeStore
        kb = PostgresKnowledgeStore(os.environ["AGENT_KNOWLEDGE_DSN"])
    else:
        raise ValueError("Unknown AGENT_KNOWLEDGE_BACKEND")
    if mode == "demo":
        seed_demo(kb, "demo")
    graph = build_flow(planner_from_env())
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
        data = {"traceId": uuid4().hex, "code": exc.code, "message": "请求未完成，请根据错误码处理。"}
        if exc.status >= 500:
            data.update(message="业务服务暂不可用，可从餐食详情手动预订或稍后查询。", actions=["browse_offers", "my_orders"])
        return JSONResponse(data, status_code=exc.status, headers=headers)

    @app.exception_handler(RequestValidationError)
    def invalid(request, exc):
        return JSONResponse({"traceId": uuid4().hex, "code": "INVALID_INPUT", "message": "请求字段不符合接口约定。"}, status_code=422)

    @app.get("/healthz")
    def health():
        return {"status": "ok", "mode": mode}

    @app.post("/internal/v1/turns", dependencies=[Depends(guard(token, "AgentServiceBearer"))],
              response_model=TurnOutput, response_model_exclude_none=True)
    def turn(body: TurnInput, x_delegation_token: Annotated[str | None, Header()] = None):
        if mode == "demo" and (body.communityId, body.memberId) != ("demo", "resident"):
            raise TurnConflict(403, "DEMO_SCOPE_ONLY")
        if mode == "java" and not re.fullmatch(r"[!-~]{1,8192}", x_delegation_token or ""):
            raise TurnConflict(401, "DELEGATION_REQUIRED")
        scope = digest(body.communityId, body.memberId, body.conversationId)
        message = digest(body.messageId)
        key = digest(scope, message)
        tools = (DemoTools(scope, key, db_path=directory / "demo.sqlite3") if mode == "demo"
                 else JavaTools(java_url, java_token, x_delegation_token, key))
        ticket = turns.begin(body.communityId, body.memberId, body.conversationId,
                             message, digest(body.event, body.text or "", body.draftId or ""))
        ctx = TurnContext(kb, body.communityId, tools, lambda args: turns.reserve_draft(ticket, args))
        try:
            memory = ticket.memory
            if ticket.draft_args:
                card = ctx.create_draft(**ticket.draft_args)
                memory = {"draftId": card["draftId"]}
                answer = reply("draft", "请在小程序确认卡上核对报价后提交。", draft=card)
            elif body.event == "order_result":
                draft_id = body.draftId or memory.get("draftId")
                if body.draftId and not turns.owns_draft(scope, body.draftId):
                    raise TurnConflict(404, "DRAFT_NOT_FOUND")
                if not draft_id:
                    answer = reply("fallback", "本次对话没有待回查的草稿，请打开「我的订单」。")
                else:
                    orders = ctx.my_orders(draft_id)
                    confirmations.observed(scope, draft_id, bool(orders))
                    answer = reply("orders", "已查到本人订单。" if orders else "尚未查到该草稿的订单。", orders=orders)
            else:
                result = graph.invoke({"text": body.text, "memory": memory, "context": ctx})
                memory, answer = result["memory"], result["reply"]
            if answer["kind"] == "draft":
                confirmations.wait(scope, answer["draft"]["draftId"])
            if answer["citations"] and not kb.valid(body.communityId, answer["citations"]):
                answer = reply("fallback", "这条规则刚刚更新，请重新查询或联系管理员。", event="faq_unanswered")
            if answer["kind"] == "fallback":
                answer["actions"] = ["view_rules", "browse_offers", "contact_admin"]
            turns.finish(ticket, memory, ctx.draft_args)
            return {"conversationId": body.conversationId, "messageId": body.messageId, **answer}
        except BaseException:
            turns.release(ticket)
            raise

    if index_token:
        @app.put("/internal/v1/knowledge/{community}/{doc_id}", dependencies=[Depends(guard(index_token, "KnowledgePublisherBearer"))])
        def publish(community: Identifier, doc_id: Identifier, body: Document):
            try:
                kb.publish(community, doc_id, body.version, body.title, [s.model_dump() for s in body.sections])
            except ValueError:
                raise TurnConflict(409, "KNOWLEDGE_VERSION_CONFLICT")
            return {"docId": doc_id, "version": body.version}

        @app.delete("/internal/v1/knowledge/{community}/{doc_id}", dependencies=[Depends(guard(index_token, "KnowledgePublisherBearer"))])
        def withdraw(community: Identifier, doc_id: Identifier):
            kb.withdraw(community, doc_id)
            return {"docId": doc_id, "published": False}

    return app
