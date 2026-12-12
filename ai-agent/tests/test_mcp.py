import json
import sys
import unittest
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client


class McpStdioTest(unittest.IsolatedAsyncioTestCase):
    async def test_real_stdio_lists_scoped_tools_and_quotes_two_servings(self):
        script = Path(__file__).resolve().parents[1] / "src" / "mcp_server.py"
        params = StdioServerParameters(command=sys.executable, args=[str(script), "--demo"])
        async with stdio_client(params) as (reader, writer):
            async with ClientSession(reader, writer) as client:
                await client.initialize()
                tools = (await client.list_tools()).tools
                self.assertEqual({t.name for t in tools}, {"search_offers", "get_my_orders", "create_draft", "search_posts"})
                for tool in tools:
                    self.assertTrue({"memberId","communityId","token"}.isdisjoint(tool.inputSchema["properties"]))
                listed = await client.call_tool("search_offers", {})
                self.assertFalse(listed.isError)
                offers = [json.loads(item.text) for item in listed.content]
                self.assertEqual(offers[0]["offerId"], "m01")
                quote = await client.call_tool("create_draft", {"offer_id":"m01", "slot":"dinner", "qty":2})
                self.assertFalse(quote.isError)
                self.assertEqual(json.loads(quote.content[0].text)["totalFen"], 3600)
                invalid = await client.call_tool("create_draft", {"offer_id":"m01", "slot":"dinner", "qty":6})
                self.assertTrue(invalid.isError)
                self.assertFalse((await client.call_tool("get_my_orders", {})).isError)


if __name__ == "__main__":
    unittest.main()
