import unittest
from unittest.mock import patch

import httpx

from test_flow import Tools
from agentflow import build_flow
from agenttools import JavaTools, ToolError
from planner import MockPlanner


def dishes(day):
    return [dict(title="番茄牛腩饭", serviceDate=day, slots=["lunch"], unitPriceFen=2350),
            dict(title="红烧猪脚饭", serviceDate=day, slots=["dinner"], unitPriceFen=1950)]


class MenuTools(Tools):
    def menu_history(self, day):
        self.calls.append(day)
        return [] if day == "2026-11-30" else dishes(day)


class HistoryTest(unittest.TestCase):
    def setUp(self):
        self.tools = MenuTools()
        self.flow = build_flow(MockPlanner())
        self.memory = {}

    def turn(self, text):
        state = self.flow.invoke(dict(text=text, memory=self.memory, context=self.tools))
        self.memory = state["memory"]
        return state["reply"]

    def test_rule_to_yesterday_then_dinner_and_back_to_live(self):
        self.turn("赴约与现场交接有什么规定")
        result = self.turn("昨天有什么饭")
        self.assertEqual(result["kind"], "text")
        for value in ("2026-12-01", "午餐", "番茄牛腩饭", "23.50", "晚餐", "红烧猪脚饭", "19.50", "不能预订"):
            self.assertIn(value, result["text"])
        self.assertNotIn("offers", result)
        self.assertNotIn("offers", self.tools.calls)
        dinner = self.turn("那晚餐呢")["text"]
        self.assertIn("红烧猪脚饭", dinner)
        self.assertNotIn("番茄", dinner)
        self.assertEqual(len(self.turn("今天有什么饭")["offers"]), 2)

    def test_date_phrases_empty_day_and_filter(self):
        for text in ("昨天的菜单", "昨天吃什么", "2026-12-01 有什么饭", "昨晚有什么菜"):
            with self.subTest(text=text):
                self.memory = {}
                result = self.turn(text)["text"]
                self.assertIn("红烧猪脚饭", result)
                if "昨晚" in text:
                    self.assertNotIn("番茄", result)
        self.assertIn("没有查到", self.turn("前天有什么饭")["text"])
        self.turn("昨天有什么饭")
        result = self.turn("20元以内")["text"]
        self.assertIn("红烧猪脚饭", result)
        self.assertNotIn("番茄", result)

    def test_unfinished_choice_cannot_leak_into_history(self):
        self.turn("帮我订两份")
        self.turn("昨天有什么饭")
        self.assertFalse({"booking", "qty", "candidateIds", "offerId"} & self.memory.keys())
        for text in ("帮我订午餐番茄牛腩饭一份", "帮我订昨天的午餐一份"):
            self.assertIn("不能预订", self.turn(text)["text"])
        self.assertFalse(any(isinstance(call, tuple) for call in self.tools.calls))

    def test_history_followups_never_quote_a_different_day(self):
        self.turn("昨日有什么饭")
        for question in ("第一份多少钱", "番茄牛腩饭多少钱"):
            answer = self.turn(question)["text"]
            self.assertIn("23.50", answer)
            self.assertNotIn("19.50", answer)
        for question in ("来一份", "第一份", "订第一份"):
            self.assertIn("不能预订", self.turn(question)["text"])
        self.assertNotIn("offers", self.tools.calls)

    def test_more_history_stays_read_only(self):
        self.tools.menu_history = lambda day: [dict(dishes(day)[0], title=f"套餐{i}") for i in range(12)]
        self.assertIn("下一页", self.turn("昨天有什么饭")["text"])
        self.assertIn("套餐11", self.turn("下一页")["text"])
        self.assertNotIn("套餐0", self.turn("第一份多少钱")["text"])
        self.assertIn("看完", self.turn("还有别的吗")["text"])
        self.assertNotIn("offers", self.tools.calls)

    def test_closed_today_and_live_tomorrow(self):
        for item in self.tools.menu:
            item["serviceDate"] = "2026-12-03"
        closed = self.turn("今天有什么饭")
        self.assertIn("截单", closed["text"])
        self.assertNotIn("offers", closed)
        self.assertIn("不能预订", self.turn("帮我订一份午餐番茄牛腩饭")["text"])
        self.assertEqual(len(self.turn("明天有什么饭")["offers"]), 2)
        self.assertEqual(self.tools.calls.count("2026-12-02"), 1)

    def test_history_is_projected_and_strictly_scoped_across_pages(self):
        def handler(request):
            self.assertEqual(request.url.path, "/internal/tools/menu-history")
            self.assertEqual(request.url.params["serviceDate"], "2026-12-01")
            if "cursor" not in request.url.params:
                row = dict(dishes("2026-12-01")[0], offerId="hidden", pickupNote="private")
                return httpx.Response(200, json=dict(items=[row], nextCursor="page2"))
            self.assertEqual(request.url.params["cursor"], "page2")
            return httpx.Response(200, json=dict(items=[dishes(last_day)[1]], nextCursor=None))

        client = JavaTools("http://127.0.0.1:8080", "test", "delegated", "history-test",
                           transport=httpx.MockTransport(handler))
        last_day = "2026-12-01"
        self.assertEqual(client.menu_history(last_day), dishes(last_day))
        last_day = "2026-12-02"
        with self.assertRaises(ToolError):
            client.menu_history("2026-12-01")

    def test_no_other_choice_at_dinner_keeps_live_or_closed_scope(self):
        for more in ("没别的了", "没有其他的了吗？", "就这些吗", "还有别的菜吗", "没别的了吗", "还有吗", "还有没有？"):
            with self.subTest(more=more):
                self.memory = {}
                self.turn("今晚有什么饭")
                with patch("agentflow.post_request", return_value=True):
                    result = self.turn(more)
                self.assertIn("晚餐", result["text"])
                self.assertIn("看完", result["text"])
                self.assertEqual(self.memory["menuScope"], {"date": "2026-12-02", "slot": "dinner"})
                self.turn("昨晚有什么饭")
                past = self.turn(more)
                self.assertIn("晚餐", past["text"])
                self.assertIn("2026-12-01", past["text"])
                self.assertNotIn("offers", past)

    def test_live_offers_request_includes_date_slot_and_large_page(self):
        def handler(request):
            self.assertEqual(request.url.path, "/internal/tools/offers")
            self.assertEqual(dict(request.url.params), {"serviceDate": "2026-12-03", "slot": "dinner", "limit": "100"})
            return httpx.Response(200, json={"items": [], "nextCursor": None})
        client = JavaTools("http://127.0.0.1:8080", "test", "delegated", "menu-test",
                           transport=httpx.MockTransport(handler))
        self.assertEqual(client.offers(day="2026-12-03", slot="dinner"), [])

    def test_calendar_dates_browse_the_same_month(self):
        self.tools.menu.append(dict(self.tools.menu[1], offerId='dec20', serviceDate="2026-12-20"))
        for query in ("12月20日晚餐有什么饭", "12 月 20 号晚餐菜单", "2026年12月20日 晚餐有什么菜"):
            with self.subTest(query=query):
                self.memory = {}
                self.assertEqual([row["offerId"] for row in self.turn(query)["offers"]], ["dec20"])
        self.assertIn("2026-12-01", self.turn("那12月1号呢")["text"])
        self.assertEqual(self.turn("12月32日有什么饭")["kind"], "clarify")
