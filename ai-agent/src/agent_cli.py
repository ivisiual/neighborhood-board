"""Run the isolated resident demo or the Java-facing HTTP service."""

import argparse
import asyncio
import os
import secrets
from functools import lru_cache
from pathlib import Path
from tempfile import TemporaryDirectory


async def demo(directory):
    import httpx
    from agent_api import create_app

    # This CLI process runs only synthetic turns. Its DB and credentials are ephemeral.
    token = secrets.token_urlsafe(24)
    os.environ.update(AGENT_MODE="demo", AGENT_SERVICE_TOKEN=token, AGENT_INDEX_TOKEN="",
                      AGENT_DATA_DIR=directory, AGENT_KNOWLEDGE_BACKEND="sqlite",
                      AGENT_CHECKPOINT_DSN="", LLM_PROVIDER="mock")
    app = create_app()
    async with app.router.lifespan_context(app), httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://demo.local"
    ) as client:
        for i, text in enumerate(("订单怎么取消？", "帮我订番茄牛腩饭", "两份", "我的订单")):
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

    path = Path(__file__).resolve().parents[1] / ".env"
    if "LLM_PROVIDER" in os.environ or not path.is_file():
        return create_app()

    @lru_cache(maxsize=1)
    def compile_flow(provider, model, key, timeout):
        settings = {"LLM_PROVIDER": provider, "LLM_MODEL": model, "LLM_API_KEY": key,
                    "LLM_TIMEOUT": timeout}
        return build_flow(planner_from_env(settings))

    def current_flow():
        settings = dotenv_values(path, interpolate=False)
        provider = settings.get("LLM_PROVIDER") or "mock"
        key = settings.get("LLM_API_KEY") or ""
        if provider == "openai" and not key.strip():
            provider = "mock"
        return compile_flow(provider, settings.get("LLM_MODEL"), key.strip(),
                            settings.get("LLM_TIMEOUT") or "12")

    return create_app(flow_for_turn=current_flow)


def main():
    parser = argparse.ArgumentParser(description="邻里集智能客服")
    parser.add_argument("command", nargs="?", choices=["demo", "serve"], default="demo")
    parser.add_argument("--port", type=int, default=8010)
    args = parser.parse_args()
    if args.command == "serve":
        import uvicorn
        uvicorn.run("agent_cli:service_app", factory=True, host="127.0.0.1", port=args.port)
    else:
        with TemporaryDirectory(prefix="neighborhood-agent-") as directory:
            asyncio.run(demo(directory))
