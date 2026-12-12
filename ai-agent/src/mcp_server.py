"""MCP over stdio. The trusted host starts one process per delegated resident turn."""

import argparse
import os
from typing import Annotated

from mcp.server.fastmcp import FastMCP
from mcp.types import ToolAnnotations
from pydantic import Field

from agenttools import DemoTools, JavaTools, Slot, ToolError
from agent_profile import load_profile
from post_skill import search_post_evidence


_MCP_TOOLS = (
    ("search_offers", "search_offers"),
    ("get_my_orders", "get_my_orders"),
    ("create_draft", "create_draft"),
    ("search_posts", "search_posts"),
)


def enabled_tool_names(profile):
    return [tool for skill, tool in _MCP_TOOLS if skill in profile.skills]


def build_server(tools, profile=None):
    if profile is None:
        profile = load_profile(os.environ.get("AGENT_PROFILE"))
    server = FastMCP("neighborhood-board")
    read = ToolAnnotations(readOnlyHint=True, openWorldHint=False)
    draft = ToolAnnotations(readOnlyHint=False, destructiveHint=False, idempotentHint=True,
                            openWorldHint=False)

    def require(skill):
        if skill not in profile.skills:
            raise ToolError(403, "SKILL_NOT_ENABLED")

    if "search_offers" in profile.skills:
        @server.tool(annotations=read)
        def search_offers() -> list[dict]:
            """查询受委托住户所在小区当前可订的餐食，价格单位为分。"""
            require("search_offers")
            return tools.offers()

    if "search_posts" in profile.skills:
        @server.tool(annotations=read)
        def search_posts(question: Annotated[str, Field(min_length=1, max_length=2000)]) -> dict:
            """从受委托住户能查看的帖子查找相关原文，可问历史发布情况。"""
            require("search_posts")
            text, refs = search_post_evidence(question, tools)
            return {"text": text, "postReferences": refs}

    if "get_my_orders" in profile.skills:
        @server.tool(annotations=read)
        def get_my_orders(draft_id: str | None = None) -> list[dict]:
            """查询受委托住户本人的订单，可按草稿号过滤。"""
            require("get_my_orders")
            return tools.my_orders(draft_id)

    if "create_draft" in profile.skills:
        @server.tool(annotations=draft)
        def create_draft(offer_id: str, slot: Slot,
                         qty: Annotated[int, Field(ge=1, le=5, strict=True)]) -> dict:
            """按照用户明确选择的餐食、餐别和份数生成报价。正式提交由住户在小程序确认。"""
            require("create_draft")
            return tools.create_draft(offer_id, slot, qty)

    return server


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--demo", action="store_true", help="use isolated synthetic meal fixtures")
    parser.add_argument("--profile", default=os.environ.get("AGENT_PROFILE") or "meal_ordering")
    args = parser.parse_args()
    os.environ["AGENT_PROFILE"] = args.profile
    profile = load_profile(args.profile)
    if args.demo:
        tools = DemoTools("stdio-demo", "demo-turn")
    else:
        required = ("JAVA_BASE_URL", "JAVA_SERVICE_TOKEN", "JAVA_DELEGATION_TOKEN", "AGENT_REQUEST_KEY")
        if any(not os.environ.get(key) for key in required):
            parser.error("Java mode requires " + ", ".join(required))
        tools = JavaTools(*(os.environ[key] for key in required))
    build_server(tools, profile).run(transport="stdio")


if __name__ == "__main__":
    main()
