import json
import sys
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from agenttools import DemoTools, JavaTools, ToolError


OFFER_ID = "00000000-0000-4000-8000-000000000301"
DRAFT_ID = "00000000-0000-4000-8000-000000000012"
ORDER_ID = "00000000-0000-4000-8000-000000000013"


class ToolsTest(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.db = Path(self.directory.name) / "demo.sqlite"
        self.instant = datetime(2026, 5, 1, 18, 0, tzinfo=ZoneInfo("Asia/Shanghai"))
        self.demo = self.demo_tools("c1/member1")

    def demo_tools(self, scope):
        return DemoTools(scope, "turn1", db_path=self.db, clock=lambda: self.instant)

    def java(self, handler):
        return JavaTools("https://java.internal", "s-service", "d-resident", "turn1",
                         transport=httpx.MockTransport(handler))

    def test_java_authority_and_projection(self):
        offer = {**self.demo.offers()[0], "offerId": OFFER_ID}
        quote = {**self.demo.create_draft("m01", "dinner", 2), "offerId": OFFER_ID, "draftId": DRAFT_ID}
        order = {k: v for k, v in quote.items() if k != "expiresAt"}
        order.update(orderId=ORDER_ID, status="SUBMITTED", createdAt=self.instant.isoformat(), version=1)
        seen = []

        def java(req):
            seen.append(req.url.path)
            self.assertEqual(req.url.host, "java.internal")
            self.assertEqual(req.headers["Authorization"], "Bearer s-service")
            self.assertEqual(req.headers["X-Delegation-Token"], "d-resident")
            if req.method == "POST":
                self.assertEqual(req.url.path, "/internal/tools/order-drafts")
                self.assertEqual(req.headers["Idempotency-Key"], "turn1")
                self.assertEqual(json.loads(req.content), {"offerId": OFFER_ID, "slot": "dinner", "qty": 2})
                return httpx.Response(200, json={**quote, "memberId": "internal"})
            if req.url.path == "/internal/tools/offers":
                return httpx.Response(200, json={"items": [{**offer, "sellerAddress": "private"}], "nextCursor": None})
            self.assertEqual(req.url.path, "/internal/tools/my-orders")
            self.assertEqual(req.url.params["draftId"], DRAFT_ID)
            return httpx.Response(200, json={"items": [{**order, "buyerOpenId": "private"}], "nextCursor": None})

        tools = self.java(java)
        self.assertEqual(tools.offers(), [offer])
        self.assertEqual(tools.create_draft(OFFER_ID, "dinner", 2), quote)
        self.assertEqual(tools.my_orders(DRAFT_ID), [order])
        self.assertEqual(len(seen), 3)

    def test_pages_follow_java_cursor_and_stop_on_invalid_or_excessive_responses(self):
        offer = {**self.demo.offers()[0], "offerId": OFFER_ID}
        next_offer = {**offer, "offerId": ORDER_ID}

        def page(request):
            cursor = request.url.params.get("cursor")
            self.assertIn(cursor, (None, "菜品/第二页"))
            return httpx.Response(200, json={"items": [offer if not cursor else next_offer],
                                             "nextCursor": None if cursor else "菜品/第二页"})

        self.assertEqual(self.java(page).offers(), [offer, next_offer])
        for payload in ({"items": []}, {"items": [], "nextCursor": ""},
                        {"items": [offer], "nextCursor": "cycle"},
                        {"items": [{**offer, "slots": ["lunch", "lunch"]}], "nextCursor": None},
                        {"items": [{**offer, "termsVersion": 0}], "nextCursor": None}):
            with self.subTest(payload=payload), self.assertRaisesRegex(ToolError, "INVALID_TOOL_RESPONSE"):
                self.java(lambda _: httpx.Response(200, json=payload)).offers()
        def unbounded(request):
            return httpx.Response(200, json={"items": [], "nextCursor": request.url.params.get("cursor", "") + "x"})
        with self.assertRaisesRegex(ToolError, "TOOL_RESULT_LIMIT"):
            self.java(unbounded).offers()

    def test_order_result_rejects_wrong_draft_or_multiple_rows(self):
        quote = self.demo.create_draft("m01", "dinner", 1)
        order = {k: v for k, v in quote.items() if k != "expiresAt"}
        order.update(offerId=OFFER_ID, draftId=DRAFT_ID, orderId=ORDER_ID, source="manual",
                     createdAt=self.instant.isoformat(), version=1, status="COMPLETED")
        for payload in ({"items": [{**order, "draftId": ORDER_ID}], "nextCursor": None},
                        {"items": [order, order], "nextCursor": None},
                        {"items": [order], "nextCursor": "another"},
                        {"items": [{**order, "status": "SUBMITTING"}], "nextCursor": None}):
            with self.subTest(payload=payload), self.assertRaisesRegex(ToolError, "INVALID_TOOL_RESPONSE"):
                self.java(lambda _: httpx.Response(200, json=payload)).my_orders(DRAFT_ID)
        result = self.java(lambda _: httpx.Response(200, json={"items": [order], "nextCursor": None})).my_orders()
        self.assertEqual(result, [order])

    def test_fixed_target_and_no_redirect_or_fallback(self):
        calls = []
        def redirect(req):
            calls.append(req.url.host)
            return httpx.Response(307, headers={"Location":"https://other.invalid/invalid"})
        with self.assertRaises(ToolError) as error:
            self.java(redirect).offers()
        self.assertEqual(error.exception.status, 502)
        self.assertEqual(calls, ["java.internal"])
        for url in ("https://u:p@server", "http://remote.invalid", "https://host/path",
                    "https://host?path=other", "file:///tmp/file"):
            with self.subTest(url=url), self.assertRaises(ValueError):
                JavaTools(url, "s", "d", "id")

    def test_failure_preserves_status_and_excludes_upstream_private_text(self):
        tools = self.java(lambda _: httpx.Response(
            403, json={"code":"MEMBER_REVOKED","message":"residency data","traceId":"sensitive"}))
        with self.assertRaises(ToolError) as error:
            tools.my_orders()
        self.assertEqual((error.exception.status, str(error.exception)), (403, "MEMBER_REVOKED"))

    def test_timeout_invalid_data_and_changed_draft_are_reported(self):
        def timeout(_):
            raise httpx.ReadTimeout("timeout")
        cases = [(timeout, 504), (lambda _: httpx.Response(200, json={"items":[{}]}), 502)]
        for handler, expected in cases:
            with self.subTest(), self.assertRaises(ToolError) as error:
                self.java(handler).offers()
            self.assertEqual(error.exception.status, expected)
        quote = {**self.demo.create_draft("m01", "dinner", 1), "offerId": OFFER_ID, "draftId": DRAFT_ID}
        with self.assertRaisesRegex(ToolError, "INVALID_TOOL_RESPONSE"):
            self.java(lambda _: httpx.Response(200, json=quote)).create_draft(OFFER_ID, "dinner", 2)

        manual_draft = {**quote, "source": "manual"}
        with self.assertRaisesRegex(ToolError, "INVALID_TOOL_RESPONSE"):
            self.java(lambda _: httpx.Response(200, json=manual_draft)).create_draft(OFFER_ID, "dinner", 1)

    def test_only_supported_draft_parameters_reach_java(self):
        def unexpected(_):
            self.fail("invalid arguments reached Java")
        tools = self.java(unexpected)
        for value in (False, True, 1.0, "2", -1, 0, 6):
            with self.subTest(value=value), self.assertRaises(ToolError):
                tools.create_draft(OFFER_ID, "dinner", value)
        with self.assertRaises(ToolError):
            tools.create_draft(OFFER_ID, "brunch", 1)
        with self.assertRaises(ToolError):
            tools.my_orders("../user/id")

    def test_demo_scope_idempotency_stock_and_restart(self):
        before = self.demo.offers()
        card = self.demo.create_draft("m01", "dinner", 2)
        self.assertEqual(card["totalFen"], 3600)
        self.instant += timedelta(minutes=1)
        self.assertEqual(self.demo_tools("c1/member1").create_draft("m01", "dinner", 2), card)
        self.assertEqual(self.demo.my_orders(card["draftId"]), [])
        self.assertEqual(self.demo.offers(), before)
        self.assertNotEqual(self.demo_tools("c2/member1").create_draft("m01", "dinner", 2)["draftId"],
                            card["draftId"])
        with self.assertRaisesRegex(ToolError, "IDEMPOTENCY_CONFLICT"):
            self.demo.create_draft("m01", "dinner", 3)
        self.instant += timedelta(minutes=9)
        with self.assertRaisesRegex(ToolError, "DRAFT_EXPIRED"):
            self.demo.create_draft("m01", "dinner", 2)


if __name__ == "__main__":
    unittest.main()
