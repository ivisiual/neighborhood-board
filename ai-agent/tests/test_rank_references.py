"""Resident turns that move from sales history to today's actual menu."""
import unittest
from unittest.mock import Mock

from agentflow import build_flow
from test_flow import Tools


class RankReferenceTest(unittest.TestCase):
    def setUp(self):
        self.flow = build_flow()
        self.ctx = Tools()
        self.ctx.meal_popularity = Mock(return_value=[
            {"title": "番茄牛腩饭", "rank": 1}, {"title": "青菜饭", "rank": 2}])
        self.ctx.visible_posts = Mock(return_value=[])
        self.ctx.offers = Mock(wraps=self.ctx.offers)
        self.memory = {}
        self.ask("昨天什么吃的卖的比较好")

    def ask(self, question, *, quote=False):
        result = self.flow.invoke({"context": self.ctx, "memory": self.memory, "text": question})
        self.memory = result["memory"]
        if not quote:
            self.assertNotIn("draft", result["reply"])
        return result["reply"]

    def test_unique_live_result_can_be_quoted_only_after_explicit_choice(self):
        self.ask("第二名今晚能订吗")
        card = self.ask("就它，来两份", quote=True)
        self.assertEqual(card["kind"], "draft")
        self.assertEqual(self.ctx.calls, ["offers", "offers", ("draft", "m2", "dinner", 2)])

    def test_menu_price_to_single_choice_then_ask_for_slot(self):
        self.ask("今天有什么饭")
        self.ask("第一个多少钱")
        self.assertIn("午餐还是晚餐", self.ask("就这个，来一份")["text"])
        self.assertEqual(self.ask("晚餐", quote=True)["kind"], "draft")
        self.assertEqual(self.ctx.calls[-1], ("draft", "m1", "dinner", 1))

    def test_no_silent_substitution_or_quotation_for_ambiguous_actions(self):
        for question in ("一份多少钱", "能来一份吗", "不要来两份", "换个菜，来两份"):
            self.ask("今天销量榜")
            self.ask("第二名今晚能订吗")
            self.ask(question)
        self.ask("今天销量榜")
        self.ask("第二名今晚能订吗")
        self.ctx.menu[1]["offerId"] = "another"
        self.ask("来一份")
        self.assertFalse(any(isinstance(call, tuple) for call in self.ctx.calls))

    def test_offers_are_not_reinterpreted_as_history_on_unavailable_period(self):
        self.assertIn("番茄牛腩饭", self.ask("第一名现在还可以买到吗")["text"])
        self.assertIn("青菜饭", self.ask("第二名也有吗")["text"])
        self.ctx.offers.reset_mock()
        self.assertEqual(self.ask("明早呢")["kind"], "clarify")
        self.ctx.offers.assert_not_called()

    def test_question_about_second_then_today_then_first(self):
        self.assertIn("青菜饭", self.ask("第二名是什么")["text"])
        self.assertEqual(self.ctx.calls, [])
        self.assertEqual([o["offerId"] for o in self.ask("今晚还能订吗？")["offers"]], ["m2"])
        self.ctx.offers.assert_called_with(day="2026-12-02", slot="dinner")
        self.assertEqual([o["offerId"] for o in self.ask("那第一名呢")["offers"]], ["m1"])
        self.ctx.offers.assert_called_with(day="2026-12-02", slot="dinner")

    def test_multi_rank_question_never_uses_inventory_for_sales(self):
        self.assertIn("销量榜", self.ask("销量前两名各卖了几份？")["text"])
        self.assertEqual("clarify", self.ask("第一和第二分别多少钱？")["kind"])
        self.ctx.offers.assert_not_called()
        self.assertIn("青菜饭", self.ask("第二名是什么")["text"])
        self.assertEqual([o["offerId"] for o in self.ask("它呢，今天还有没")["offers"]], ["m2"])
        self.ctx.offers.assert_called_with(day="2026-12-02", slot=None)

    def test_recheck_stock_and_price_without_mistaking_sales_for_inventory(self):
        sold = self.ask("第一名卖了多少份")["text"]
        self.assertIn("销量榜", sold)
        self.ctx.offers.assert_not_called()
        self.assertIn("青菜饭单价 14.00 元", self.ask("第二名多少钱")["text"])
        self.ctx.menu[0]["remainingQty"] = 4
        answer = self.ask("第一名今天还有几份？")
        self.assertIn("番茄牛腩饭还剩 4 份", answer["text"])
        self.assertNotIn("青菜饭", answer["text"])
        self.assertEqual(self.memory["candidateIds"], ["m1"])

    def test_rank_to_total_to_cheaper_menu_query(self):
        self.assertIn("青菜饭", self.ask("第二名叫什么名字")["text"])
        self.assertIn("28.00", self.ask("那两份一共多少钱")["text"])
        self.assertIn("36.00", self.ask("第一名两份多少钱")["text"])
        cheaper = self.ask("有比它便宜的吗")
        self.assertEqual([row["offerId"] for row in cheaper["offers"]], ["m2"])
        self.assertNotIn("rankedMenu", self.memory)

    def test_different_day_and_missing_offer_never_substitute_similar_dish(self):
        self.ctx.menu[1]["title"] += "加蛋"
        self.assertEqual(self.ask("第２名今晚能订吗")["offers"], [])
        self.assertEqual(self.ask("那明天呢")["offers"], [])
        self.ctx.offers.assert_called_with(day="2026-12-03", slot="dinner")
        self.assertNotIn("candidateIds", self.memory)
        self.assertEqual(self.ask("给我来两份第二名")["offers"], [])

    def test_tied_or_missing_rank_never_selects_a_dish(self):
        self.ctx.meal_popularity.return_value.append({"title": "青椒肉丝", "rank": 2})
        self.ask("今天销量榜")
        both = self.ask("第二名呢")
        self.assertIn("并列", both["text"])
        self.assertIn("青椒肉丝", both["text"])
        self.assertEqual(self.ask("现在还有吗")["kind"], "clarify")
        self.assertEqual(self.ask("第三名多少钱")["kind"], "clarify")
        self.ctx.offers.assert_not_called()

    def test_topic_change_stops_rank_references(self):
        self.ask("第二名多少钱")
        self.ask("看看我的订单")
        self.assertNotIn("rankedMenu", self.memory)
        self.ctx.offers.reset_mock()
        self.ask("那第一名呢")
        self.ctx.offers.assert_not_called()

    def test_historical_and_private_requests_never_select_live_rows(self):
        for text in ("昨天第二名还剩几份", "谁订了第二名的菜", "第一名的买家电话"):
            self.ask("昨天销量榜")
            self.ask(text)
        self.ctx.offers.assert_not_called()
