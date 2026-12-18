"""Run the isolated resident demo or the Java-facing HTTP service."""

import argparse
import asyncio
import json
import os
import secrets
from functools import lru_cache
from pathlib import Path
from tempfile import TemporaryDirectory


async def demo(directory):
    import httpx
    from agent_api import create_app
    from agent_profile import load_profile

    # This CLI process runs only synthetic turns. Its DB and credentials are ephemeral.
    token = secrets.token_urlsafe(24)
    os.environ.update(AGENT_MODE="demo", AGENT_SERVICE_TOKEN=token, AGENT_INDEX_TOKEN="",
                      AGENT_DATA_DIR=directory, AGENT_KNOWLEDGE_BACKEND="sqlite",
                      AGENT_CHECKPOINT_DSN="", LLM_PROVIDER="mock")
    profile = load_profile(os.environ.get("AGENT_PROFILE"))
    app = create_app(profile=profile)
    samples = profile.demo or ("你好",)
    async with app.router.lifespan_context(app), httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://demo.local"
    ) as client:
        for i, text in enumerate(samples):
            response = await client.post("/internal/v1/turns", headers={"Authorization": "Bearer " + token},
                json={"communityId":"demo", "memberId":"resident", "conversationId":"sample",
                      "messageId":str(i), "text":text})
            response.raise_for_status()
            data = response.json()
            print(f"住户：{text}\n助手：{data['text']}")
            if data["citations"]:
                ref = data["citations"][0]
                print(f"依据：{ref['title']} v{ref['version']} / {ref['section']}")
            if "draft" in data:
                card = data["draft"]
                print(f"草稿：{card['title']} × {card['qty']}，合计 {card['totalFen'] / 100:.2f} 元。")
            print()


def service_app():
    """The local serve command picks up saved model settings on the next text turn."""
    from agent_api import create_app
    from agentflow import build_flow
    from dotenv import dotenv_values
    from planner import planner_from_env
    from agent_profile import load_profile

    profile = load_profile(os.environ.get("AGENT_PROFILE"))
    path = Path(__file__).resolve().parents[1] / ".env"
    if "LLM_PROVIDER" in os.environ or not path.is_file():
        return create_app(profile=profile)

    @lru_cache(maxsize=1)
    def compile_flow(provider, model, key, timeout):
        settings = {"LLM_PROVIDER": provider, "LLM_MODEL": model, "LLM_API_KEY": key,
                    "LLM_TIMEOUT": timeout}
        return build_flow(planner_from_env(settings, profile), profile)

    def current_flow():
        settings = dotenv_values(path, interpolate=False)
        provider = settings.get("LLM_PROVIDER") or "mock"
        key = settings.get("LLM_API_KEY") or ""
        if provider == "openai" and not key.strip():
            provider = "mock"
        return compile_flow(provider, settings.get("LLM_MODEL"), key.strip(),
                            settings.get("LLM_TIMEOUT") or "12")

    return create_app(flow_for_turn=current_flow, profile=profile)


def main():
    parser = argparse.ArgumentParser(description="邻里集智能客服")
    parser.add_argument("command", nargs="?", choices=["demo", "serve", "studio", "export-knowledge"], default="demo")
    parser.add_argument("--port", type=int)
    parser.add_argument("--profile", default=os.environ.get("AGENT_PROFILE") or "meal_ordering")
    parser.add_argument("--document", help="导出指定文档的 Java 知识草稿 JSON；省略时列出可选文档")
    args = parser.parse_args()
    os.environ["AGENT_PROFILE"] = args.profile
    if args.document and args.command != "export-knowledge":
        parser.error("--document 只适用于 export-knowledge")
    if args.command == "export-knowledge":
        from agent_profile import load_profile
        docs = load_profile(args.profile).documents
        if args.document is None:
            for doc in docs:
                print(f"{doc['id']}\t{doc['title']}")
            return
        doc = next((doc for doc in docs if doc["id"] == args.document), None)
        if doc is None:
            parser.error(f"找不到知识文档 {args.document}")
        print(json.dumps({"title": doc["title"], "sections": doc["sections"]}, ensure_ascii=False, indent=2))
        return
    if args.command == "studio":
        import uvicorn
        from studio import create_studio
        uvicorn.run(create_studio(), host="127.0.0.1", port=args.port or 8020, access_log=False)
        return
    if args.command == "serve":
        import uvicorn
        uvicorn.run("agent_cli:service_app", factory=True, host="127.0.0.1", port=args.port or 8010)
    else:
        with TemporaryDirectory(prefix="neighborhood-agent-") as directory:
            asyncio.run(demo(directory))
