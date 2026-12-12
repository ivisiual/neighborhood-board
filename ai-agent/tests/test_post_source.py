import unittest
from datetime import date

import httpx

from agenttools import JavaTools, ToolError
from post_source import visible_posts


FIRST = "00000000-0000-4000-8000-000000000111"
SECOND = "00000000-0000-4000-8000-000000000222"


class PostSourceTests(unittest.TestCase):
    @staticmethod
    def tools(handle):
        return JavaTools("https://backend.test", "test-service", "test-delegation", "test-turn",
                         transport=httpx.MockTransport(handle))

    @staticmethod
    def row(key=FIRST, **changes):
        return dict({"postId": key, "title": "取回闲置茶杯", "body": "有一只玻璃杯可以转让。",
                     "category": "idle", "state": "open", "createdAt": "2026-11-25T16:30:00Z",
                     "serviceDate": None, "cutoffAt": None}, **changes)

    def test_history_uses_delegation_and_shanghai_publication_date_on_every_page(self):
        row = self.row()
        closed = self.row(SECOND, state="closed", serviceDate="2026-11-22")
        seen = []
        def page(request):
            self.assertEqual(request.method, "GET")
            self.assertEqual(request.url.path, "/internal/tools/posts")
            self.assertEqual(request.headers["Authorization"], "Bearer test-service")
            self.assertEqual(request.headers["X-Delegation-Token"], "test-delegation")
            self.assertNotIn("Idempotency-Key", request.headers)
            params = dict(request.url.params)
            cursor = params.pop("cursor", None)
            seen.append(cursor)
            self.assertEqual(params, {"mode": "history", "limit": "100", "sinceDate": "2026-11-26"})
            card = closed if cursor else row
            return httpx.Response(200, json={"items": [{**card, "ownerId": "sensitive"}],
                                             "nextCursor": None if cursor else "page-2"})
        self.assertEqual(visible_posts(self.tools(page), history=True, since=date(2026, 11, 26)), [row, closed])
        self.assertEqual(seen, [None, "page-2"])

    def test_empty_results_and_unavailable_source_are_distinct(self):
        def empty(request):
            self.assertEqual(dict(request.url.params), {"mode": "current", "limit": "100"})
            return httpx.Response(200, json={"items": [], "nextCursor": None})
        self.assertEqual(visible_posts(self.tools(empty)), [])
        def revoked(request):
            if request.url.params.get("cursor"):
                return httpx.Response(403, json={"code": "MEMBER_REVOKED"})
            return httpx.Response(200, json={"items": [self.row()], "nextCursor": "page-2"})
        with self.assertRaisesRegex(ToolError, "MEMBER_REVOKED"):
            visible_posts(self.tools(revoked))

    def test_ineligible_or_malformed_evidence_is_rejected(self):
        for history, fields in ((True, {"state": "hidden"}), (False, {"state": "closed"}),
                                (True, {"createdAt": "2026-11-25T15:59:59Z"}), (True, {"postId": "not-a-post"}),
                                (False, {"cutoffAt": "2026-12-05T14:00:00"})):
            with self.subTest(fields=fields), self.assertRaisesRegex(ToolError, "INVALID_TOOL_RESPONSE"):
                tools = self.tools(lambda _: httpx.Response(200, json={
                    "items": [self.row(**fields)], "nextCursor": None}))
                visible_posts(tools, history=history, since=date(2026, 11, 26))

    def test_capped_result_fails_instead_of_reporting_no_match(self):
        def page(request):
            cursor = request.url.params.get("cursor", "0")
            return httpx.Response(200, json={"items": [], "nextCursor": str(int(cursor) + 1)})
        with self.assertRaisesRegex(ToolError, "TOOL_RESULT_LIMIT"):
            visible_posts(self.tools(page))
