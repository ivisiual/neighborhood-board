"""Run the isolated resident demo or the Java-facing HTTP service."""

# 先从末尾 main 看命令如何分流。想跟读一次完整对话，先用 demo，掌握请求结构后再读 service_app。
import argparse
import asyncio
import json
import os
import secrets
from functools import lru_cache
from pathlib import Path
from tempfile import TemporaryDirectory


# 演示仍通过 FastAPI 的请求校验和业务处理函数，只用进程内的模拟传输，方便单步调试。
async def demo(directory):
    import httpx
    from agent_api import create_app
    from agent_profile import load_profile

    # This CLI process runs only synthetic turns. Its DB and credentials are ephemeral.
    # 每次运行重新生成服务令牌，演示数据放入这次独享的目录。下面主动指定 mock，不需要模型密钥。
    token = secrets.token_urlsafe(24)
    os.environ.update(AGENT_MODE="demo", AGENT_SERVICE_TOKEN=token, AGENT_INDEX_TOKEN="",
                      AGENT_DATA_DIR=directory, AGENT_KNOWLEDGE_BACKEND="sqlite",
                      AGENT_CHECKPOINT_DSN="", LLM_PROVIDER="mock")
    # 同一条命令用 --profile after_sales 即可换成售后问答。示例问句来自该助手 agent.yaml 里的 demo。
    profile = load_profile(os.environ.get("AGENT_PROFILE"))
    app = create_app(profile=profile)
    samples = profile.demo or ("你好",)
    # lifespan_context 管理启动和关闭。ASGITransport 将 HTTP 请求直接交给 app，所以 demo.local 无须解析。
    async with app.router.lifespan_context(app), httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://demo.local"
    ) as client:
        # 这几轮共用 conversationId 才能连续追问。每个新问题换 messageId，相同编号只留给同一消息的重试。
        for i, text in enumerate(samples):
            response = await client.post("/internal/v1/turns", headers={"Authorization": "Bearer " + token},
                json={"communityId":"demo", "memberId":"resident", "conversationId":"sample",
                      "messageId":str(i), "text":text})
            # 非成功状态在这里抛出。成功后从 JSON 分别取气泡文字、规则来源和报价卡片，三者用途各异。
            response.raise_for_status()
            data = response.json()
            print(f"住户：{text}\n助手：{data['text']}")
            if data["citations"]:
                ref = data["citations"][0]
                print(f"依据：{ref['title']} v{ref['version']} / {ref['section']}")
            # 后端金额以分计，显示时除以 100 并保留两位小数。这里打印到终端不会提交订单。
            if "draft" in data:
                card = data["draft"]
                print(f"草稿：{card['title']} × {card['qty']}，合计 {card['totalFen'] / 100:.2f} 元。")
            print()


# serve 模式的应用工厂。助手配置在这里加载一次，模型设置能否随下一轮变化取决于下面的分支。
def service_app():
    """The local serve command picks up saved model settings on the next text turn."""
    from agent_api import create_app
    from agentflow import build_flow
    from dotenv import dotenv_values
    from planner import planner_from_env
    from agent_profile import load_profile

    profile = load_profile(os.environ.get("AGENT_PROFILE"))
    path = Path(__file__).resolve().parents[1] / ".env"
    # 进程已显式指定 LLM_PROVIDER，或没有配置文件时，交给 create_app 在启动时直接构建图。
    if "LLM_PROVIDER" in os.environ or not path.is_file():
        return create_app(profile=profile)

    # lru_cache 只保留最近一组参数的编译结果。参数相同就复用图，改变型号等设置后下一次调用重新编译。
    @lru_cache(maxsize=1)
    def compile_flow(provider, model, key, timeout):
        settings = {"LLM_PROVIDER": provider, "LLM_MODEL": model, "LLM_API_KEY": key,
                    "LLM_TIMEOUT": timeout}
        return build_flow(planner_from_env(settings, profile), profile)

    # 这个函数由文本回合按需调用。只重新读取模型相关设置，改助手技能列表仍需重新加载助手配置。
    def current_flow():
        settings = dotenv_values(path, interpolate=False)
        provider = settings.get("LLM_PROVIDER") or "mock"
        key = settings.get("LLM_API_KEY") or ""
        # 这里对配置文件选择的 OpenAI 做缺密钥回退。排查为何走 mock 时还要检查上面的环境变量分支。
        if provider == "openai" and not key.strip():
            provider = "mock"
        return compile_flow(provider, settings.get("LLM_MODEL"), key.strip(),
                            settings.get("LLM_TIMEOUT") or "12")

    # 传函数名表示把“如何获取图”交给 API。若现在就写 current_flow()，得到的将是某一次编译结果。
    return create_app(flow_for_turn=current_flow, profile=profile)


# argparse 把命令行转换成 args。command 可省略，此时默认 demo，程序答完配置里的几句话就退出。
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
    # 导出命令只打印可供 Java 使用的知识草稿。未给编号时列目录，给了编号时打印标题和章节，不触发发布。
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
    # 工作台和住户服务是两个独立应用。前者默认监听回环地址 8020，用于检查路由、工具、检索和模型调试。
    if args.command == "studio":
        import uvicorn
        from studio import create_studio
        uvicorn.run(create_studio(), host="127.0.0.1", port=args.port or 8020, access_log=False)
        return
    # factory=True 表示让 Uvicorn 调用 service_app 构造应用，8010 是此命令未传端口时的默认值。
    if args.command == "serve":
        import uvicorn
        uvicorn.run("agent_cli:service_app", factory=True, host="127.0.0.1", port=args.port or 8010)
    else:
        # 退出 with 后演示目录自动清理。希望下一次进程还能看到记录时，要先分清使用的是哪种启动方式。
        with TemporaryDirectory(prefix="neighborhood-agent-") as directory:
            asyncio.run(demo(directory))
