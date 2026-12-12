"""Short recommendations and dates stay in the live menu of the active profile."""
import tempfile
import unittest
from unittest.mock import patch

from agent_profile import load_profile
from planner import quantity
from tests.test_dialogue import play


class MenuRoutingTests(unittest.TestCase):
    def test_menu_skill_is_enough_for_diet_and_budget_followups(self):
        profile = load_profile("meal_ordering")
        profile.skills = ("search_offers",)
        profile.workflows = ()
        with tempfile.TemporaryDirectory() as directory, patch("planner.MockPlanner.plan",
                side_effect=AssertionError("menu requests should not need a remote model")):
            turns = play(profile, [{"text": s} for s in ("今天有什么菜", "有什么好吃的素菜 15元以下的",
                         "那晚餐呢", "预算改成20元呢")], directory)
        for turn in turns:
            self.assertEqual(turn["body"]["kind"], "offers")
            self.assertEqual(turn["tools"], ["offers"])

    def test_menu_limits_do_not_override_rules_privacy_or_other_services(self):
        questions = ("明天会下雨吗", "邻居的订单哪些低于15元？", "迟到扣15元有什么规定？")
        for q, tool in zip(questions, [None, None, "search_rules"]):
            with self.subTest(q=q):
                turn, = play("meal_ordering", [{"text": q}])
                self.assertNotIn("offers", turn["tools"])
                self.assertNotIn("create_draft", turn["tools"])
                if tool:
                    self.assertIn(tool, turn["tools"])
        after, = play("after_sales", [{"text": "有什么好吃的素菜 15元以下的"}])
        self.assertNotIn("offers", after["tools"])

    def test_ordinal_is_not_an_order_quantity(self):
        self.assertIsNone(quantity("我想看看第一份"))
        self.assertEqual(quantity("第二份，帮我订三份"), 3)
        self.assertEqual(quantity("要一份"), 1)
