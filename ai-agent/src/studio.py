"""Local-only workbench. No Java credentials, resident data or production service calls."""
from collections import OrderedDict
from contextlib import asynccontextmanager
from datetime import date, datetime
import json
import os
from pathlib import Path
import re
from threading import RLock
from time import perf_counter
from uuid import uuid4

from dotenv import dotenv_values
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
from planner import FunctionPlanner, MockPlanner, planner_from_env, safe_signals
from preferences import Preferences, CHOICES
from turn_store import TurnStore
from studio_documents import MAX_BYTES, preview
from studio_model import compose_lookup, direct_chat

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "studio"
PROFILES = ("meal_ordering", "after_sales")
POSTS = json.loads((ROOT / "profiles/meal_ordering/eval/post_retrieval.json").read_text(encoding="utf8"))


def elapsed(start):
    return round((perf_counter() - start) * 1000, 2)


# 从这里看本机工作台怎样找到真实规划器。浏览器只选择模式，模型名称和凭证由服务进程读取。
def configured_planner():
    """Match serve's choice of process settings or local .env, never browser-supplied credentials."""
    try:
        settings = os.environ if "LLM_PROVIDER" in os.environ else dotenv_values(ROOT / ".env", interpolate=False)
        planner = planner_from_env({"LLM_PROVIDER": settings.get("LLM_PROVIDER") or "mock",
                                    "LLM_MODEL": settings.get("LLM_MODEL"),
                                    "LLM_API_KEY": (settings.get("LLM_API_KEY") or "").strip(),
                                    "LLM_TIMEOUT": settings.get("LLM_TIMEOUT") or "12"})
    except (OSError, TypeError, ValueError):
        return None
    # 这里还检查名称格式，减少把密钥误当作名称展示的风险。没有可用规划器时交给调用方提示。
    if (isinstance(planner, FunctionPlanner)
            and re.fullmatch(r"[a-zA-Z0-9_.:-]{1,96}", planner.model)
            and not planner.model.startswith("sk-") and planner.model != planner.key):
        return planner
    return None


# 输入和输出用量可能分别缺失。只有两个分项都拿到时才能据此算总量，未知用量不能当成零。
def usage_counts(usage):
    """Copy only provider-reported counts. Missing usage is distinct from zero tokens."""
    def count(data, key):
        value = data.get(key) if isinstance(data, dict) else None
        return value if type(value) is int and value >= 0 else None

    incoming, outgoing = count(usage, "input_tokens"), count(usage, "output_tokens")
    total = count(usage, "total_tokens")
    if total is None and incoming is not None and outgoing is not None:
        total = incoming + outgoing
    if total is None and incoming is None and outgoing is None:
        return None
    return {"input": incoming, "output": outgoing, "total": total,
            "cached": count(usage.get("input_tokens_details"), "cached_tokens"),
            "reasoning": count(usage.get("output_tokens_details"), "reasoning_tokens")}


class ObservedPreferences(Preferences):
    handled = False

    def command(self, text):
        message = super().command(text)
        self.handled = bool(message)
        return message


# 工作台使用演示工具。看见 visible_posts 调用只能说明走到了查帖路径，不能证明开发库里有这些帖。
class Fixtures(DemoTools):
    def visible_posts(self, *, history=False, since=None):
        # Shift the synthetic corpus as a unit so the rolling date windows remain meaningful.
        offset = self._clock().date() - date.fromisoformat(POSTS["today"])
        return [dict(p, createdAt=(datetime.fromisoformat(p["createdAt"].replace("Z", "+00:00"))
                                  + offset).isoformat())
                for p in POSTS["posts"] if history or p["state"] == "open"]


# Trace 在普通 TurnContext 上增加观察能力。单步调试时可分别看规划记录、检索命中和工具调用。
class Trace(TurnContext):
    def __init__(self, lab, session):
        tools = Fixtures(lab.profile.scope_for("demo", "tester", session), uuid4().hex,
                         db_path=lab.directory / "drafts.sqlite")
        super().__init__(lab.kb, "demo", tools, lambda _: None, lab.profile)
        self.hits, self.calls, self.generation, self.planning = [], [], {}, []

    def observe_plan(self, name, prompt, payload, status, usage, result, ms):
        self.planning.append({"name": name, "prompt": prompt, "input": payload, "status": status,
                              "usage": usage_counts(usage), "result": result, "ms": ms})

    def search_rules(self, query):
        self._allow("answer_policy")
        self.hits = self.knowledge.ranked(self.profile.community_key(self.community), query)
        return [item["citation"] for item in self.hits]


class Observed:
    """Record counts and the aggregate ranking window, never resident data or prompts."""
    def __init__(self, ctx):
        self.ctx = ctx

    # 访问包装对象上不存在的属性时，Python 才调用 __getattr__。普通属性直接转交，被观察的工具多包一层。
    def __getattr__(self, name):
        attr = getattr(self.ctx, name)
        if name not in {"list_rules", "search_rules", "visible_posts", "offers", "menu_history",
                        "meal_popularity", "my_orders", "create_draft"}:
            return attr

        # 这里返回的 call 保留了上面的 attr。等业务节点真正执行工具时再开始计时。
        def call(*args, **kwargs):
            start = perf_counter()
            result = attr(*args, **kwargs)
            item = {"name": name, "count": len(result) if isinstance(result, list) else 1,
                    "ms": elapsed(start)}
            # 记录实际发给工具的统计区间和餐次。这样评测可以发现“意图对了，日期算错了”。
            if name == "meal_popularity":
                start_day, end_day, slot = args
                item["scope"] = {"start": start_day.isoformat(), "end": end_day.isoformat(), "slot": slot}
            self.ctx.calls.append(item)
            return result
        return call


# 一个 Lab 对应一套助手配置。SQLite 文件放在各自的目录，demo 小区和正式 Java 住户数据分开。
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
        # 默认复用模拟规划器的图。下方只有启用 live 的请求才另外取真实规划器。
        self.graph = build_flow(MockPlanner(), self.profile)
        self.turns = TurnStore(self.directory / "preferences.sqlite")
        # 常规工作流和直接聊天各用一个有序字典。即便浏览器传相同 session，两种模式也不会共用上下文。
        self.sessions = OrderedDict()
        self.direct_sessions = OrderedDict()
        self.lock = RLock()

    # 从页面请求 /api/{name}/chat 跟到这里。先校验选项，再在同一把锁下读取和更新该助手的状态。
    def chat(self, text, session, generate=False, live=False, model_debug=False, direct=False):
        if ((direct or model_debug) and not live) or (direct and (model_debug or generate)):
            raise HTTPException(422, "请仅选择一个有效的模型调试模式。")
        with self.lock:
            return self._chat(text, session, generate, live, model_debug, direct)

    def _chat(self, text, session, generate, live, model_debug, direct):
        start = last = perf_counter()
        ctx = Trace(self, session)
        ctx.preferences = ObservedPreferences(self.turns, self.profile, "demo", "tester")
        graph = self.graph
        planning = {"live": live, "modelDebug": model_debug, "direct": direct,
                    "model": None, "calls": ctx.planning}
        if live:
            planner = configured_planner()
            if planner is None:
                raise HTTPException(409, "当前没有配置可用的规划模型。请检查本机设置或关闭真实规划。")
            planner.observe = ctx.observe_plan
            planning["model"] = planner.model
            # direct 会在此提前返回，把输入送去直接聊天。跳过图、规则和工具，不能用这个模式验证业务能力。
            if direct:
                answer = direct_chat(planner, self.direct_sessions, session, text)
                call = ctx.planning[0]
                return {"reply": answer, "trace": {
                    "intent": "direct_chat", "skill": "direct_chat", "ms": elapsed(start),
                    "nodes": [{"name": "direct_chat", "ms": call["ms"]}], "tools": [], "hits": [],
                    "planner": planning, "generation": {}, "prompt": call["prompt"], "context": call["input"]}}
            graph = build_flow(planner, self.profile, verify_direct_match=model_debug)
        # generate 单独控制规则摘录的润色。它与使用真实规划器是两个开关。
        if generate:
            ctx.generate = generator(self.profile, ctx.generation)
        before = self.sessions.get(session, {})
        nodes, route, final = [], {}, {}
        # stream_mode="updates" 让我们逐节点看状态增量。这里每次迭代代表图的更新，不代表吐出了一个字。
        for update in graph.stream({"text": text, "context": Observed(ctx), "memory": before},
                                   stream_mode="updates"):
            for name, delta in update.items():
                nodes.append({"name": name, "ms": elapsed(last)})
                last = perf_counter()
                # route 方便解释为什么选了这个技能，remember 才带回最终答复与下一轮记忆。
                if name == "route":
                    route = delta
                if name == "remember":
                    final = delta
        answer, memory = final["reply"], final["memory"]
        # 最终展示前再次检查规则引用。验证通过才提交偏好，更新工作台进程内的会话。
        if answer["citations"] and not self.kb.valid(self.community, answer["citations"]):
            raise HTTPException(409, "资料已更新，请重新提问")
        ctx.preferences.commit()
        self.sessions[session] = memory
        # 每次使用后把当前会话移到末尾。超过 64 个时淘汰排在最前面的会话，已保存的偏好另存于数据库。
        self.sessions.move_to_end(session)
        if len(self.sessions) > 64:
            self.sessions.popitem(last=False)
        intent = getattr(route.get("plan"), "intent", None)
        node = nodes[-2]["name"] if len(nodes) > 3 else "route"
        skill = {"rule": "answer_policy", "offers": "search_offers", "posts": "search_posts",
                 "orders": "get_my_orders", "book": "meal_booking", "confirm": "meal_booking"}.get(node, node)
        if any(c["name"] == "list_rules" for c in ctx.calls):
            skill = "answer_policy"
        if ctx.preferences.handled:
            skill = "preferences"
            intent = "preferences"
        if node == "meal_popularity":
            intent = node
        if listing := route.get("listing"):
            intent = listing["category"]
        # 开启真实规划也可能没有模型请求。看本轮是否走了本地路径，再看调试模式是否尝试编排查询结果。
        if live and not ctx.planning:
            if model_debug:
                reason = compose_lookup(planner, skill, text, answer, planner.timeout - (perf_counter() - start),
                                        popularity=memory.get("mealPopularity"), listing=memory.get("listing"))
                if ctx.planning:
                    nodes.append({"name": "compose_lookup", "ms": ctx.planning[-1]["ms"]})
                else:
                    planning["skipReason"] = reason
            else:
                planning["skipReason"] = "按需规划，本轮由本地流程完成"
        # hits 是候选片段，selected 才说明最后实际引用。区分两者才能判断是没检索到还是没选上。
        for hit in ctx.hits:
            hit["selected"] = hit["citation"] in answer["citations"]
        if generate and not ctx.generation:
            ctx.generation["status"] = "本轮没有可润色的规则摘录"
        # 页面里的“回复”和“追踪”在这里汇合。先看 nodes，再对比 tools、hits、planner 和 generation。
        return {"reply": answer, "trace": {
            "intent": intent or ("casual_chat" if route.get("chat") else answer["kind"]),
            "skill": skill, "ms": elapsed(start), "nodes": nodes, "tools": ctx.calls, "hits": ctx.hits,
            "planner": planning, "generation": ctx.generation, "prompt": self.profile.model_instructions,
            "context": {"profile": self.profile.id, "before": sorted(before), "after": sorted(memory),
                        "signals": safe_signals(text, self.profile.signal_terms),
                        **({"listing": listing} if listing else {})}}}


class Question(BaseModel):
    text: str = Field(min_length=1, max_length=500, pattern=r"\S")
    session: str = Field(pattern="^[a-zA-Z0-9-]{1,64}$")
    generate: bool = False
    live: bool = Field(default=False, strict=True)
    modelDebug: bool = Field(default=False, strict=True)
    direct: bool = Field(default=False, strict=True)


def offline_encoder():
    os.environ.setdefault("HF_HOME", str(ROOT / ".runtime/hf"))
    os.environ["HF_HUB_OFFLINE"] = "1"
    from pgknowledge import BGEEncoder
    try:
        return BGEEncoder()
    except (ImportError, OSError):
        return None


# 这是独立的 FastAPI 应用。住户服务的入口另见 agent_api.create_app。
def create_studio(directory=None, *, vectors=True):
    root = Path(directory or ROOT / ".runtime/studio")
    labs = {}
    lock = RLock()
    encoder = offline_encoder() if vectors else None

    # 首次使用某个助手才创建 Lab，以后按同一个名字复用。关闭工作台时由 lifespan 释放已打开的知识库。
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
        # 检查工作台专用请求头。它配合本机监听和 Host 限制使用，不承担正式住户身份验证。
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
        if file not in {"studio.css", "studio.js", "logo.svg"}:
            raise HTTPException(404)
        return FileResponse(WEB / file)

    @app.get("/api/{name}/model")
    def model(name: str):
        if name not in PROFILES:
            raise HTTPException(404, "未知助手")
        planner = configured_planner()
        return {**model_status(), "planner": {"ready": planner is not None,
                                              "model": planner.model if planner else None}}

    @app.post("/api/{name}/chat")
    def chat(name: str, body: Question):
        try:
            return lab(name).chat(body.text, body.session, body.generate, body.live, body.modelDebug, body.direct)
        except ToolError as exc:
            raise HTTPException(exc.status, "演示工具未能完成，请核对所选餐食和份数") from exc

    @app.get("/api/{name}/documents")
    def documents(name: str):
        item = lab(name)
        return {"documents": item.kb.list_rules(item.community, limit=-1),
                "encoder": "BGE · 512 维" if encoder else "仅词项 · 未加载本地 BGE"}

    # 预览只解析文件并暂存结果。大文件要在读取过程中就控制大小，再交给 studio_documents。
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
        # 上传内容经解析后换一个随机预览号，后续发布提交这个号，从服务端取回已经预览过的材料。
        token = uuid4().hex
        with item.lock:
            _, active = item.kb.version(item.community, doc["id"])
            if not active:
                item.previews[token] = doc
                # 每个助手最多暂存八份待发布预览。旧号可能因淘汰或服务重启而失效。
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
            # 用户预览时到点击发布之间，别人可能已发布相同资料。写入前持锁重新核实当前版本。
            version, active = item.kb.version(item.community, doc["id"])
            if active:
                raise HTTPException(409, "相同内容已经入库")
            result = item.kb.publish(item.community, doc["id"], version+1, doc["title"], doc["sections"])
            # 成功后移除预览号。重复点击不能复用这次预览创建第二个版本。
            del item.previews[token]
            return result

    @app.post("/api/{name}/withdraw/{doc}/{version}")
    def withdraw(name: str, doc: str, version: int):
        item = lab(name)
        with item.lock:
            # 仅允许撤回这里上传且仍生效的对应版本，防止页面上过时的按钮撤回更新后的内容。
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

    # 工作台评测入口。实际用例来自对应 profile 的 eval 目录，比较规则在 studio_eval.py。
    @app.post("/api/{name}/evaluate")
    def run_suite(name: str):
        from studio_eval import evaluate
        item = lab(name)
        with item.lock:
            return evaluate(name, encoder, output=item.directory)

    return app
