"""A request to skip tastes is scoped to one menu, never to the resident profile."""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from agent_profile import load_profile
from agentflow import build_flow
from menu_filters import is_filter_followup, parse_menu_update
from planner import MockPlanner
from preferences import Preferences
from tests.test_flow import Tools
from turn_store import TurnStore


class MealPreferencePauseTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.store = TurnStore(Path(directory.name) / "turns.sqlite")
        self.flow = build_flow(MockPlanner())
        self.ctx = Tools()
        self.memory = {}
        self.turn("请记住我只吃素食")

    def turn(self, text):
        self.ctx.calls.clear()
        prefs = Preferences(self.store, load_profile("meal_ordering"), "home", "resident")
        self.ctx.preferences = prefs
        with patch("planner.MockPlanner.plan", side_effect=AssertionError("must be local")):
            result = self.flow.invoke({"text": text, "memory": self.memory, "context": self.ctx})
        prefs.commit()
        self.memory = result["memory"]
        self.assertEqual(prefs.read(), ["vegetarian"])
        self.assertNotIn("draft", result["reply"])
        return result["reply"]

    def menu(self, text, expected):
        reply = self.turn(text)
        self.assertEqual(self.ctx.calls, ["offers"], reply["text"])
        self.assertCountEqual([row["title"] for row in reply["offers"]], expected, reply["text"])
        return reply["text"]

    def test_pause_once_then_restore_in_same_and_fresh_conversations(self):
        note = self.menu("这顿先不管忌口，今晚能吃啥", ["番茄牛腩饭", "青菜饭"])
        self.assertIn("这次", note)
        self.assertIn("过敏", note)
        self.assertIn("供餐人", note)
        self.assertNotIn("按你保存的", note)
        self.menu("那晚餐呢", ["青菜饭"])
        self.menu("这次忽略我的口味偏好，今晚有什么菜？", ["番茄牛腩饭", "青菜饭"])
        self.memory = {}
        self.menu("今天有什么饭", ["青菜饭"])

    def test_start_after_saving_and_temporarily_pause_prior_menu_filter(self):
        self.menu("这顿先不管忌口", ["番茄牛腩饭", "青菜饭"])
        self.menu("今晚想看不带肉的菜", ["青菜饭"])
        self.menu("这顿先不管忌口", ["番茄牛腩饭", "青菜饭"])
        self.menu("那晚餐呢", ["青菜饭"])

    def test_short_follow_up_keeps_budget_and_newly_stated_restrictions(self):
        self.menu("今晚每份不超过十五块的饭有哪些", ["青菜饭"])
        self.menu("这顿先不管忌口", ["青菜饭"])
        self.menu("这餐先不用考虑我的口味，预算改成20元", ["番茄牛腩饭", "青菜饭"])
        self.menu("这回不看偏好，还是只看素菜", ["青菜饭"])

    def test_no_pause_from_negation_and_no_safety_guarantee_for_allergies(self):
        for message in ("这顿别忽略忌口", "这次不要不管我的偏好", "记住不吃肉", "这餐先不管价格"):
            with self.subTest(message=message):
                self.assertFalse(parse_menu_update(message).pause_preferences)
        self.assertTrue(is_filter_followup("这顿先不管忌口"))
        self.assertFalse(is_filter_followup("这顿先不管忌口，最近有没有二手车"))
        for message in ("我对花生过敏，这顿先不管忌口，今晚能吃啥？", "这次先忽略过敏，帮我订一份今晚的番茄牛腩饭"):
            with self.subTest(message=message):
                reply = self.turn(message)
                self.assertEqual(self.ctx.calls, [])
                self.assertNotIn("offers", reply)
                self.assertIn("过敏", reply["text"])
                self.assertIn("供餐人", reply["text"])
                self.assertNotRegex(reply["text"], "放心|保证|安全|不会过敏")
