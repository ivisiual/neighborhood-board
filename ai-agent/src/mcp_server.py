"""MCP over stdio. The trusted host starts one process per delegated resident turn."""

# 阅读路线｜MCP 让外部宿主发现工具、读懂参数并发起调用。这里用标准输入输出收发协议消息。
# 先读 main 选择数据来源，再读 build_server 注册函数，最后跟到 agenttools.py 看实际业务请求。
# 这条入口可以单独运行。小程序 HTTP 聊天使用的 LangGraph 也能直接复用底层工具。
import argparse
import os
from typing import Annotated

# FastMCP 根据函数签名、类型和文档字符串生成工具描述。下方三引号里的说明会供客户端读取。
from mcp.server.fastmcp import FastMCP
from mcp.types import ToolAnnotations
from pydantic import Field

# DemoTools 与 JavaTools 提供相同用途的方法。这里负责适配协议，具体数据访问交给传入的实例。
from agenttools import DemoTools, JavaTools, Slot, ToolError
from agent_profile import load_profile
from post_skill import search_post_evidence


# 每一对按“配置里的技能名、对外展示的工具名”排列。仅这里列出的能力参与下方名单计算。
_MCP_TOOLS = (
    ("search_offers", "search_offers"),
    ("get_my_orders", "get_my_orders"),
    ("create_draft", "create_draft"),
    ("search_posts", "search_posts"),
)


# 列表推导式先检查 skill 是否启用，再收集对应的 tool。这个函数本身不会注册或执行工具。
def enabled_tool_names(profile):
    # 例如 after_sales 只开了 answer_policy，它不在 _MCP_TOOLS 中，因此列表为 []。政策问答仍可由图处理。
    return [tool for skill, tool in _MCP_TOOLS if skill in profile.skills]


# 显式传入 profile 时用调用方指定的助手，直接调用且没传时才去读环境变量。
def build_server(tools, profile=None):
    if profile is None:
        profile = load_profile(os.environ.get("AGENT_PROFILE"))
    # 创建服务对象仅完成初始化。等 main 调用 run 后，进程才开始等待客户端请求。
    server = FastMCP("neighborhood-board")
    # ToolAnnotations 给客户端描述副作用。查询只读，生成草稿会写入报价，相同请求可按幂等键重试。
    read = ToolAnnotations(readOnlyHint=True, openWorldHint=False)
    # openWorldHint=False 表示面向限定的业务系统。提示本身不执行权限检查，也不会让写操作自动幂等。
    draft = ToolAnnotations(readOnlyHint=False, destructiveHint=False, idempotentHint=True,
                            openWorldHint=False)

    # 这里有两次能力检查。外层 if 决定注册哪些函数，真正调用时 require 再查一次当前助手的技能。
    def require(skill):
        if skill not in profile.skills:
            raise ToolError(403, "SKILL_NOT_ENABLED")

    # 以菜单工具为例，执行到装饰器时登记名称、参数和描述。等客户端调用后，才进入下面的函数体。
    if "search_offers" in profile.skills:
        @server.tool(annotations=read)
        def search_offers() -> list[dict]:
            """查询受委托住户所在小区当前可订的餐食，价格单位为分。"""
            # 客户端无须传小区号或住户号。Java 模式下，查询所属住户由宿主提供的委托信息决定。
            require("search_offers")
            return tools.offers()

    # Annotated 把字符串和长度限制写在一起。传空串或超过 2000 个字符的参数会被工具入口校验。
    if "search_posts" in profile.skills:
        @server.tool(annotations=read)
        def search_posts(question: Annotated[str, Field(min_length=1, max_length=2000)]) -> dict:
            """从受委托住户能查看的帖子查找相关原文，可问历史发布情况。"""
            require("search_posts")
            # 帖子技能同时返回可读的回答和原帖引用。拆开元组后给两部分起固定的字段名，便于客户端渲染。
            text, refs = search_post_evidence(question, tools)
            return {"text": text, "postReferences": refs}

    # draft_id 可省略。省略时查本人订单，传入时可核实某一张报价是否已有对应订单。
    if "get_my_orders" in profile.skills:
        @server.tool(annotations=read)
        def get_my_orders(draft_id: str | None = None) -> list[dict]:
            """查询受委托住户本人的订单，可按草稿号过滤。"""
            require("get_my_orders")
            return tools.my_orders(draft_id)

    # 这是本文件唯一注册的写工具。Slot 限定餐次，qty 要求真正的整数且在 1 到 5 之间。
    if "create_draft" in profile.skills:
        @server.tool(annotations=draft)
        def create_draft(offer_id: str, slot: Slot,
                         qty: Annotated[int, Field(ge=1, le=5, strict=True)]) -> dict:
            """按照用户明确选择的餐食、餐别和份数生成报价。正式提交由住户在小程序确认。"""
            # 例如选好晚餐两份，这里只把菜品编号、餐次和份数交给工具。金额由工具返回，不能由调用者填写。
            require("create_draft")
            return tools.create_draft(offer_id, slot, qty)

    # 返回已注册好的服务实例，测试可以检查它提供了哪些工具，不必真的开启标准输入输出循环。
    return server


# 以演示模式启动可在 ai-agent 目录执行 .venv/bin/python src/mcp_server.py --demo
# 它等待的是 MCP 客户端发来的协议请求。不要往标准输出 print 调试文字，否则会混入消息流。
def main():
    parser = argparse.ArgumentParser(description=__doc__)
    # store_true 表示命令带 --demo 时为真。助手配置优先用 --profile，其次读环境，最后默认邻里订餐。
    parser.add_argument("--demo", action="store_true", help="use isolated synthetic meal fixtures")
    parser.add_argument("--profile", default=os.environ.get("AGENT_PROFILE") or "meal_ordering")
    args = parser.parse_args()
    os.environ["AGENT_PROFILE"] = args.profile
    profile = load_profile(args.profile)
    # 本地练习使用固定演示范围和请求键。同一演示进程反复调用草稿工具时，要注意同一键的重放语义。
    if args.demo:
        tools = DemoTools("stdio-demo", "demo-turn")
    else:
        # Java 模式下这四项必须由可信宿主准备。缺失时只报变量名，避免将凭证写入错误信息。
        required = ("JAVA_BASE_URL", "JAVA_SERVICE_TOKEN", "JAVA_DELEGATION_TOKEN", "AGENT_REQUEST_KEY")
        if any(not os.environ.get(key) for key in required):
            parser.error("Java mode requires " + ", ".join(required))
        # 星号按元组顺序将四个值展开为 JavaTools 的四个位置参数，顺序要和构造函数保持一致。
        tools = JavaTools(*(os.environ[key] for key in required))
    # 服务运行期间复用这次创建的 tools。宿主按住户委托轮次隔离进程，避免把上一轮的身份带给下一位用户。
    build_server(tools, profile).run(transport="stdio")


# 直接运行文件时才进入 main。其他模块 import 本文件只会获得定义，不会阻塞在协议循环里。
if __name__ == "__main__":
    main()
