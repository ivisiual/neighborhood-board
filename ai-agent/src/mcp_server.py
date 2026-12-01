"""MCP over stdio. The trusted host starts one process per delegated resident turn."""

import argparse
import os
from typing import Annotated

from mcp.server.fastmcp import FastMCP
from mcp.types import ToolAnnotations
from pydantic import Field

from agenttools import DemoTools, JavaTools, Slot


def build_server(tools):
    server = FastMCP("neighborhood-board")
    read = ToolAnnotations(readOnlyHint=True, openWorldHint=False)
    draft = ToolAnnotations(readOnlyHint=False, destructiveHint=False, idempotentHint=True,
                            openWorldHint=False)

    @server.tool(annotations=read)
    def search_offers() -> list[dict]:
        """查询受委托住户所在小区当前可订的餐食，价格单位为分。"""
        return tools.offers()

    @server.tool(annotations=read)
    def get_my_orders(draft_id: str | None = None) -> list[dict]:
        """查询受委托住户本人的订单，可按草稿号过滤。"""
        return tools.my_orders(draft_id)

    @server.tool(annotations=draft)
    def create_draft(offer_id: str, slot: Slot,
                     qty: Annotated[int, Field(ge=1, le=5, strict=True)]) -> dict:
        """按照用户明确选择的餐食、餐别和份数生成报价。正式提交由住户在小程序确认。"""
        return tools.create_draft(offer_id, slot, qty)

    return server


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--demo", action="store_true", help="use isolated synthetic meal fixtures")
    args = parser.parse_args()
    if args.demo:
        tools = DemoTools("stdio-demo", "demo-turn")
    else:
        required = ("JAVA_BASE_URL", "JAVA_SERVICE_TOKEN", "JAVA_DELEGATION_TOKEN", "AGENT_REQUEST_KEY")
        if any(not os.environ.get(key) for key in required):
            parser.error("Java mode requires " + ", ".join(required))
        tools = JavaTools(*(os.environ[key] for key in required))
    build_server(tools).run(transport="stdio")


if __name__ == "__main__":
    main()
