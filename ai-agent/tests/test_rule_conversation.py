"""A rule directory is a conversation about the publications the resident just saw."""
import unittest
from unittest.mock import Mock, patch

from agent_profile import load_profile
from rule_catalog import catalog_turn
from tests.test_dialogue import play


class RuleConversationTests(unittest.TestCase):
    def test_resident_can_choose_by_position_or_topic_without_a_model(self):
        profile = load_profile("meal_ordering")
        profile.documents = [doc for doc in profile.documents
                             if doc["id"] in {"community_comments", "community_charter", "pickup_handoff"}]
        questions = ("你是谁", "有什么规则", "2", "我想看看留言那份", "管理员是谁")
        with patch("planner.MockPlanner.plan", side_effect=AssertionError("unexpected model call")):
            turns = play(profile, [{"text": question} for question in questions])
        self.assertTrue(all(turn["status"] == 200 for turn in turns), turns)
        intro, directory, second, comments, contact = [turn["body"] for turn in turns]
        self.assertEqual([turn["body"]["kind"] for turn in turns],
                         ["text", "sources", "sources", "sources", "text"])
        self.assertTrue(all(not turn["body"].get("actions") for turn in turns))
        self.assertIn("邻里小帮手", intro["text"])
        self.assertIn("微信群", contact["text"])
        cards = directory["citations"]
        self.assertEqual({card["docId"] for card in cards},
                         {"community_comments", "community_charter", "pickup_handoff"})
        self.assertEqual(second["citations"], [cards[1]])
        self.assertEqual(second["text"], cards[1]["quote"])
        self.assertEqual(comments["citations"][0]["docId"], "community_comments")

    def test_ordinal_is_bound_to_version_and_previous_list(self):
        context = Mock()
        profile = load_profile("after_sales")
        def card(key, version):
            return dict(docId=key, version=version, title="售后"+key, section="须知", quote="原文"+key)
        a, b, b2 = card("a", 1), card("b", 1), card("b", 2)
        context.list_rules.return_value = [a, b]
        overview = catalog_turn("都有哪些政策？", {"draftId": "pending"}, profile, context)
        self.assertEqual(overview["memory"]["draftId"], "pending")
        context.list_rules.return_value = [b, a]
        chosen = catalog_turn("第二篇", overview["memory"], profile, context)
        self.assertEqual(chosen["reply"]["citations"], [b])
        context.list_rules.return_value = [b2, a]
        refreshed = catalog_turn("第二篇", overview["memory"], profile, context)
        self.assertIn("变化", refreshed["reply"]["text"])
        self.assertEqual(refreshed["reply"]["citations"], [b2, a])
        context.list_rules.return_value = []
        empty = catalog_turn("第二篇", overview["memory"], profile, context)
        self.assertEqual(empty["reply"]["citations"], [])
        self.assertNotIn("ruleChoices", empty["memory"])

    def test_specific_questions_and_ordinals_outside_a_directory_stay_on_their_own_route(self):
        profile = load_profile("meal_ordering")
        context = Mock()
        for question in ("取餐有什么规则", "取消订单有哪些规定", "第二个", "2", "留言那份"):
            self.assertIsNone(catalog_turn(question, {}, profile, context))
        profile.skills = ()
        self.assertIsNone(catalog_turn("有什么规则", {}, profile, context))
        context.list_rules.assert_not_called()

    def test_a_new_topic_ends_the_numbered_rule_list(self):
        turns = play("meal_ordering", [{"text": text} for text in
                     ["这个小区有哪些规定", "管理员是谁", "第二个"]])
        self.assertEqual(turns[0]["body"]["kind"], "sources")
        self.assertEqual(turns[1]["body"]["kind"], "text")
        self.assertNotEqual(turns[2]["body"]["kind"], "sources")
