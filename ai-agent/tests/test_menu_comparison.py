"""A follow-up to a price or stock question is a read-only comparison."""
import unittest

from agentflow import build_flow
from test_flow import Tools


class MenuComparisonTest(unittest.TestCase):
    def setUp(self):
        self.flow, self.ctx, self.memory = build_flow(), Tools(), {}
        self.ask("今晚有什么饭")

    def ask(self, question):
        state = self.flow.invoke({"text": question, "context": self.ctx, "memory": self.memory})
        self.memory = state["memory"]
        self.assertNotIn("draft", state["reply"])
        return state["reply"]

    def test_compare_original_positions_after_live_list_reorders(self):
        self.assertIn("14.00", self.ask("第二个多少钱")["text"])
        self.ctx.menu.reverse()
        first = self.ask("那第一个呢？")
        self.assertIn("18.00", first["text"])
        self.assertEqual(self.memory["candidateIds"], ["m1"])
        self.assertIn("青菜饭", self.ask("第二个多少钱")["text"])
        self.assertNotIn("booking", self.memory)
        self.assertEqual(self.ctx.calls, ["offers"] * 4)

    def test_ask_for_remaining_stock_after_previous_item_disappears(self):
        self.ask("第一个还剩几份")
        self.ctx.menu[1]["offerId"] = "replaced"
        self.assertEqual(self.ask("那第二道呢")["offers"], [])
        self.assertNotIn("booking", self.memory)

    def test_compare_price_then_get_cheaper_options_in_same_meal(self):
        self.ctx.menu.append(dict(self.ctx.menu[0], offerId="lunch", slots=["lunch"], unitPriceFen=200))
        self.ask("第一个多少钱")
        self.ctx.menu[0]["unitPriceFen"] = 2100
        self.ctx.menu.append(dict(self.ctx.menu[0], offerId="same", unitPriceFen=1800))
        cheaper = self.ask("还有更便宜点的吗")
        self.assertEqual([x["offerId"] for x in cheaper["offers"]], ["m2"])
        self.assertEqual(self.memory["menuScope"]["slot"], "dinner")
        self.assertEqual(self.memory["menuFilters"]["max_fen"], 1799)

    def test_comparison_is_cleared_after_topic_change(self):
        self.ask("第一个多少钱")
        self.ask("我的订单")
        self.assertNotIn("menuComparison", self.memory)
        self.assertNotIn("offers", self.ask("那第二个呢"))

    def test_reverse_relative_price_respects_original_budget_and_slot(self):
        self.ctx.menu.append(dict(self.ctx.menu[0], offerId="costly", unitPriceFen=2200))
        self.ask("今晚20元以内的菜有哪些")
        self.ask("第二个多少钱")
        lower = self.ask("有更便宜的吗")
        self.assertEqual(lower["offers"], [])
        self.assertNotIn("13.99", lower["text"])
        higher = self.ask("那贵一点呢")
        self.assertEqual([o["offerId"] for o in higher["offers"]], ["m1"])
        self.assertEqual(self.memory["menuScope"]["slot"], "dinner")
        self.ask("不看价格了")
        self.assertNotIn("relativePrice", self.memory)

    def test_comparison_preserves_estimated_servings_only_for_reading(self):
        self.ask("第二个多少钱")
        self.assertIn("28.00", self.ask("两份多少钱")["text"])
        self.assertIn("36.00", self.ask("那第一个呢")["text"])
        self.assertNotIn("booking", self.memory)

    def test_total_and_stock_follow_the_visible_dish_without_leaking_other_cards(self):
        self.ask("第二个多少钱")
        for question in ("那两份一共多少钱？", "剩几份"):
            answer = self.ask(question)
            self.assertEqual([row["offerId"] for row in answer["offers"]], ["m2"])
            self.assertIn("28.00" if "钱" in question else "还剩 3 份", answer["text"])
        self.assertEqual(self.ctx.calls, ["offers"] * 4)
