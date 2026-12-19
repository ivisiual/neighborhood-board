"""Colloquial, dated budget follow-ups on an existing menu."""
import unittest
from unittest.mock import patch

from agentflow import build_flow
from dialogue import menu_browse_request
from menu_filters import MenuFilters, parse_menu_update
from planner import MockPlanner
from tests.test_flow import Tools


class MenuBudgetFollowupsTest(unittest.TestCase):
    def setUp(self):
        self.flow = build_flow(MockPlanner())
        self.ctx = Tools()
        self.ctx.menu.extend([
            dict(self.ctx.menu[1], offerId="noodles", title="青菜面", slots=["lunch"], unitPriceFen=1250),
            dict(self.ctx.menu[1], offerId="tofu", title="清炒豆腐", unitPriceFen=1950),
            dict(self.ctx.menu[1], offerId="tomorrow", serviceDate="2026-12-03", slots=["lunch"]),
        ])
        self.memory = {}

    def browse(self, message, expected):
        self.ctx.calls.clear()
        with patch("planner.MockPlanner.plan", side_effect=AssertionError("must stay local")):
            result = self.flow.invoke({"text": message, "memory": self.memory, "context": self.ctx})
        self.memory = result["memory"]
        reply = result["reply"]
        self.assertEqual(self.ctx.calls, ["offers"], (message, reply))
        self.assertEqual(reply["kind"], "offers")
        self.assertCountEqual([row["offerId"] for row in reply["offers"]], expected, (message, reply))
        return reply["text"]

    def test_today_maximum_clear_and_change_slot(self):
        self.browse("今天有什么饭", ["m1", "m2", "noodles", "tofu"])
        self.browse("今天有啥15块以内的", ["m2", "noodles"])
        self.assertEqual(self.memory["menuFilters"]["max_fen"], 1500)
        answer = self.browse("不看价格了", ["m1", "m2", "noodles", "tofu"])
        self.assertNotIn("菜单上的餐食价格", answer)
        self.assertNotIn("单价", answer)
        self.assertNotIn("menuFilters", self.memory)
        self.browse("那晚餐呢", ["m1", "m2", "tofu"])
        self.assertEqual(self.memory["menuScope"], {"date":"2026-12-02", "slot":"dinner"})

    def test_budget_after_price_detail_restores_the_filtered_menu(self):
        self.browse("今晚20元以内的素菜有哪些", ["m2", "tofu"])
        self.browse("第二个多少钱", ["tofu"])
        self.browse("不看价格了", ["m2", "tofu"])
        self.browse("今晚有啥18到20块的", ["tofu"])
        self.browse("今天预算改到15块看看", ["m2"])
        self.browse("先别取消预算", ["m2"])
        self.browse("价格先不看了", ["m2", "tofu"])
        self.assertEqual(self.memory["menuFilters"], {"min_fen":None, "max_fen":None, "diet":"vegetarian"})
        self.assertEqual(self.memory["menuScope"]["slot"], "dinner")

    def test_colloquial_prices_keep_diet_and_resolve_dates_for_tool(self):
        self.browse("今天想看素菜", ["m2", "noodles", "tofu"])
        self.browse("晚上还有啥不超过十五块的呀", ["m2"])
        self.browse("那今晚有啥十四到二十块的？", ["m2", "tofu"])
        self.browse("明天中午有十五元以下的吗", ["tomorrow"])
        self.assertEqual(self.memory["menuScope"], {"date":"2026-12-03", "slot":"lunch"})
        self.browse("今天中午有没13块内的", [])
        self.browse("不考虑价格了", ["noodles"])

    def test_clear_only_removes_price_and_never_inherits_a_different_subject(self):
        before = MenuFilters(1000, 1500, "vegetarian")
        memory = {"menuScope":{"slot":"dinner"}, "menuFilters":{"max_fen":1500}}
        for text in ("价格先不看了", "去掉价格筛选吧", "把预算限制取消", "先不管预算", "不用考虑价钱了"):
            with self.subTest(text=text):
                self.assertTrue(menu_browse_request(text, memory))
                self.assertEqual(parse_menu_update(text).apply(before), MenuFilters(diet="vegetarian"))
        for text in ("我今天有15块以内的订单吗", "今天有15块以内的闲置吗", "不看价格了，看看二手车",
                     "有15块以内的二手电饭锅吗", "预算不限的机票", "今天有啥15块以内的玩具",
                     "不看价格了，查看我的订单", "迟到罚15元吗", "今天有15分钟以内的吗"):
            with self.subTest(text=text):
                self.assertFalse(menu_browse_request(text, memory))
        self.assertFalse(menu_browse_request("今天有啥15块以内的", {}))
        self.assertFalse(parse_menu_update("先别取消价格限制").clear_price)
