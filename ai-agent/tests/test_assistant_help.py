"""Answers about the service itself stay local and follow the selected profile."""

import unittest
from unittest.mock import patch

from tests.test_dialogue import play


class AssistantHelpTest(unittest.TestCase):
    def test_identity_capabilities_and_admin_contact_use_no_model_or_business_tools(self):
        questions = ["你是谁", "你能帮我做什么？", "管理员是谁", "怎么联系本小区的管理员？"]
        with patch("planner.MockPlanner.plan", side_effect=AssertionError("service information is local")):
            results = play("meal_ordering", [{"text": q} for q in questions])
        for result in results:
            self.assertEqual(result["status"], 200)
            self.assertEqual(result["body"]["kind"], "text")
            self.assertEqual(result["tools"], [])
            self.assertEqual(result["body"]["citations"], [])
            self.assertNotIn("event", result["body"])
        self.assertIn("邻里小帮手", results[0]["body"]["text"])
        self.assertIn("订单", results[1]["body"]["text"])
        self.assertNotEqual(results[0]["body"]["text"], results[1]["body"]["text"])
        for result in results[2:]:
            self.assertIn("小区微信群", result["body"]["text"])
        self.assertIn("名单", results[2]["body"]["text"])

    def test_profile_and_privacy_boundaries_and_a_second_valid_request(self):
        other = play("after_sales", [{"text": "请问你是谁呀？"}, {"text": "你会做什么？"}])
        for result in other:
            self.assertIn("售后", result["body"]["text"])
            self.assertNotIn("邻里", result["body"]["text"])
        mixed, private = play("meal_ordering", [
            {"text": "你好，你是谁？顺便看看今晚有什么饭"},
            {"text": "管理员是谁？顺便查一下邻居的订单"},
        ])
        self.assertEqual(mixed["body"]["kind"], "offers")
        self.assertIn("邻里小帮手", mixed["body"]["text"])
        self.assertEqual(mixed["tools"], ["offers"])
        self.assertEqual(private["body"]["kind"], "fallback")
        self.assertEqual(private["tools"], [])

    def test_asking_for_help_preserves_the_booking_and_concrete_rules(self):
        started, aside, completed, specific = play("meal_ordering", [
            {"text": "帮我订番茄牛腩饭"},
            {"text": "怎么找管理员？"},
            {"text": "晚餐两份"},
            {"conversation": "rules", "text": "收到邻居邀请以后还要管理员批准吗？"},
        ])
        self.assertEqual(started["body"]["kind"], "clarify")
        self.assertEqual(aside["body"]["kind"], "text")
        self.assertEqual(completed["body"]["kind"], "draft")
        self.assertEqual(completed["body"]["draft"]["qty"], 2)
        self.assertEqual(specific["body"]["kind"], "sources")
