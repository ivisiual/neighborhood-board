"""Local-only workbench. No Java credentials, resident data or production service calls."""
from collections import OrderedDict
from contextlib import asynccontextmanager
from datetime import date, datetime
import json
from pathlib import Path
from threading import RLock
from time import perf_counter
from uuid import uuid4

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel, Field
from starlette.middleware.trustedhost import TrustedHostMiddleware

from agent_api import TurnContext
from agent_profile import load_profile
from agentflow import build_flow
from agenttools import DemoTools, ToolError
from knowledge import KnowledgeStore
from grounded_answer import generator, model_status
from planner import MockPlanner, safe_signals
from preferences import Preferences, CHOICES
from turn_store import TurnStore
from studio_documents import MAX_BYTES, preview

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "studio"
PROFILES = ("meal_ordering", "after_sales")
POSTS = json.loads((ROOT / "profiles/meal_ordering/eval/post_retrieval.json").read_text(encoding="utf8"))


def elapsed(start):
    return round((perf_counter() - start) * 1000, 2)


class Fixtures(DemoTools):
    def visible_posts(self, *, history=False, since=None):
        # Shift the synthetic corpus as a unit so the rolling date windows remain meaningful.
        offset = self._clock().date() - date.fromisoformat(POSTS["today"])
        return [dict(p, createdAt=(datetime.fromisoformat(p["createdAt"].replace("Z", "+00:00"))
                                  + offset).isoformat())
                for p in POSTS["posts"] if history or p["state"] == "open"]


class Trace(TurnContext):
    def __init__(self, lab, session):
        tools = Fixtures(lab.profile.scope_for("demo", "tester", session), uuid4().hex,
                         db_path=lab.directory / "drafts.sqlite")
        super().__init__(lab.kb, "demo", tools, lambda _: None, lab.profile)
        self.hits, self.calls, self.generation = [], [], {}

    def search_rules(self, query):
        self._allow("answer_policy")
        self.hits = self.knowledge.ranked(self.profile.community_key(self.community), query)
        return [item["citation"] for item in self.hits]


class Observed:
    """Observe method boundaries without logging arguments, tokens or resident identifiers."""
    def __init__(self, ctx):
        self.ctx = ctx

    def __getattr__(self, name):
        attr = getattr(self.ctx, name)
        if name not in {"list_rules", "search_rules", "visible_posts", "offers", "my_orders", "create_draft"}:
            return attr

        def call(*args, **kwargs):
            start = perf_counter()
            result = attr(*args, **kwargs)
            self.ctx.calls.append({"name": name, "count": len(result) if isinstance(result, list) else 1,
                                   "ms": elapsed(start)})
            return result
        return call


class Lab:
    def __init__(self, directory, profile, encoder=None):
        self.directory = Path(directory) / profile
        self.directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.profile = load_profile(profile)
        self.community = self.profile.community_key("demo")
        self.kb = KnowledgeStore(self.directory / "rules.sqlite", self.profile.lexicon, embedder=encoder)
        self.profile.install_knowledge(self.kb, "demo")
        self.kb.backfill(self.community)
        self.previews = OrderedDict()
        self.graph = build_flow(MockPlanner(), self.profile)
        self.turns = TurnStore(self.directory / "preferences.sqlite")
        self.sessions = OrderedDict()
        self.lock = RLock()

    def chat(self, text, session, generate=False):
        with self.lock:
            return self._chat(text, session, generate)

    def _chat(self, text, session, generate):
        start = last = perf_counter()
        ctx = Trace(self, session)
        ctx.preferences = Preferences(self.turns, self.profile, "demo", "tester")
        if generate:
            ctx.generate = generator(self.profile, ctx.generation)
        before = self.sessions.get(session, {})
        nodes, route, final = [], {}, {}
        for update in self.graph.stream({"text": text, "context": Observed(ctx), "memory": before},
                                        stream_mode="updates"):
            for name, delta in update.items():
                nodes.append({"name": name, "ms": elapsed(last)})
                last = perf_counter()
                if name == "route":
                    route = delta
                if name == "remember":
                    final = delta
        answer, memory = final["reply"], final["memory"]
        if answer["citations"] and not self.kb.valid(self.community, answer["citations"]):
            raise HTTPException(409, "资料已更新，请重新提问")
        ctx.preferences.commit()
        self.sessions[session] = memory
        self.sessions.move_to_end(session)
        if len(self.sessions) > 64:
            self.sessions.popitem(last=False)
        intent = getattr(route.get("plan"), "intent", None)
        node = nodes[-2]["name"] if len(nodes) > 3 else "route"
        skill = {"rule": "answer_policy", "offers": "search_offers", "posts": "search_posts",
                 "orders": "get_my_orders", "book": "meal_booking", "confirm": "meal_booking"}.get(node, node)
        if any(c["name"] == "list_rules" for c in ctx.calls):
            skill = "answer_policy"
        if ctx.preferences.change is not None:
            skill = "preferences"
        if generate and not ctx.generation:
            ctx.generation["status"] = "本轮没有可润色的规则摘录"
        return {"reply": answer, "trace": {
            "intent": intent or ("casual_chat" if route.get("chat") else answer["kind"]),
            "skill": skill, "ms": elapsed(start), "nodes": nodes, "tools": ctx.calls, "hits": ctx.hits,
            "generation": ctx.generation, "prompt": self.profile.model_instructions,
            "context": {"profile": self.profile.id, "before": sorted(before), "after": sorted(memory),
                        "signals": safe_signals(text, self.profile.signal_terms)}}}


class Question(BaseModel):
    text: str = Field(min_length=1, max_length=500, pattern=r"\S")
    session: str = Field(pattern="^[a-zA-Z0-9-]{1,64}$")
    generate: bool = False


def offline_encoder():
    import os
    os.environ.setdefault("HF_HOME", str(ROOT / ".runtime/hf"))
    os.environ["HF_HUB_OFFLINE"] = "1"
    from pgknowledge import BGEEncoder
    try:
        return BGEEncoder()
    except (ImportError, OSError):
        return None


def create_studio(directory=None, *, vectors=True):
    root = Path(directory or ROOT / ".runtime/studio")
    labs = {}
    lock = RLock()
    encoder = offline_encoder() if vectors else None

    def lab(name):
        if name not in PROFILES:
            raise HTTPException(404, "未知助手")
        with lock:
            if name not in labs:
                labs[name] = Lab(root, name, encoder)
            return labs[name]

    @asynccontextmanager
    async def lifespan(_):
        yield
        for item in labs.values():
            item.kb.close()

    app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost"])

    @app.middleware("http")
    async def local_only(request, call_next):
        if request.url.path.startswith("/api/") and request.headers.get("x-studio") != "local":
            return JSONResponse({"detail": "仅允许本机工作台访问"}, 403)
        response = await call_next(request)
        response.headers["Content-Security-Policy"] = "default-src 'self'; frame-ancestors 'none'; object-src 'none'"
        response.headers["Cache-Control"] = "no-store"
        return response

    @app.get("/")
    def home():
        return FileResponse(WEB / "index.html")

    @app.get("/assets/{file}")
    def asset(file: str):
        if file not in {"studio.css", "studio.js"}:
            raise HTTPException(404)
        return FileResponse(WEB / file)

    @app.get("/api/{name}/model")
    def model(name: str):
        if name not in PROFILES:
            raise HTTPException(404, "未知助手")
        return model_status()

    @app.post("/api/{name}/chat")
    def chat(name: str, body: Question):
        try:
            return lab(name).chat(body.text, body.session, body.generate)
        except ToolError as exc:
            raise HTTPException(exc.status, "演示工具未能完成，请核对所选餐食和份数") from exc

    @app.get("/api/{name}/documents")
    def documents(name: str):
        item = lab(name)
        return {"documents": item.kb.list_rules(item.community, limit=-1),
                "encoder": "BGE · 512 维" if encoder else "仅词项 · 未加载本地 BGE"}

    @app.post("/api/{name}/preview")
    async def parse(name: str, filename: str, request: Request):
        from starlette.concurrency import run_in_threadpool
        item = await run_in_threadpool(lab, name)
        data = bytearray()
        async for block in request.stream():
            if len(data) + len(block) > MAX_BYTES:
                raise HTTPException(413, "文件超过 4 MB")
            data.extend(block)
        try:
            doc = await run_in_threadpool(preview, filename, bytes(data))
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
        return await run_in_threadpool(stage, item, doc)

    def stage(item, doc):
        token = uuid4().hex
        with item.lock:
            _, active = item.kb.version(item.community, doc["id"])
            if not active:
                item.previews[token] = doc
                if len(item.previews) > 8:
                    item.previews.popitem(last=False)
        return {"token": token, "duplicate": bool(active), **doc}

    @app.post("/api/{name}/publish/{token}")
    def publish(name: str, token: str):
        item = lab(name)
        with item.lock:
            doc = item.previews.get(token)
            if not doc:
                raise HTTPException(409, "预览已失效，请重新上传")
            version, active = item.kb.version(item.community, doc["id"])
            if active:
                raise HTTPException(409, "相同内容已经入库")
            result = item.kb.publish(item.community, doc["id"], version+1, doc["title"], doc["sections"])
            del item.previews[token]
            return result

    @app.post("/api/{name}/withdraw/{doc}/{version}")
    def withdraw(name: str, doc: str, version: int):
        item = lab(name)
        with item.lock:
            if not doc.startswith("upload-") or item.kb.version(item.community, doc) != (version, True):
                raise HTTPException(409, "只能撤回当前生效的上传版本")
            return item.kb.withdraw(item.community, doc, version)

    @app.post("/api/{name}/search")
    def search(name: str, body: Question):
        item = lab(name)
        return item.kb.ranked(item.community, body.text)

    def prefs(name):
        if name != "meal_ordering":
            raise HTTPException(404, "此助手不使用饮食偏好")
        item = lab(name)
        return Preferences(item.turns, item.profile, "demo", "tester")

    @app.get("/api/{name}/preferences")
    def get_preferences(name: str):
        return {"choices": CHOICES, "values": prefs(name).read()}

    @app.post("/api/{name}/preferences")
    def set_preferences(name: str, items: list[str]):
        values = prefs(name)
        if not set(items) <= CHOICES.keys():
            raise HTTPException(422, "未知偏好")
        values.stage(items)
        values.commit()
        return get_preferences(name)

    @app.get("/api/local-answers")
    def local_answers():
        path = root / "local-answers.json"
        return json.loads(path.read_text(encoding="utf8")) if path.is_file() else None

    @app.get("/api/{name}/reports")
    def reports(name: str):
        folder = lab(name).directory
        files = sorted(folder.glob("report-*.json"), reverse=True)[:10]
        return [json.loads(p.read_text(encoding="utf8")) for p in files]

    @app.post("/api/{name}/evaluate")
    def run_suite(name: str):
        from studio_eval import evaluate
        item = lab(name)
        with item.lock:
            return evaluate(name, encoder, output=item.directory)

    return app
