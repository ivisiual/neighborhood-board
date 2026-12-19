"""Resident-managed dietary memory, including partial edits across sessions."""
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from agent_profile import load_profile
from preferences import Preferences, personalize
from studio import create_studio
from turn_store import TurnStore


class PreferenceEditsTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.store = TurnStore(self.root/"turns.sqlite")
        self.profile = load_profile("meal_ordering")

    def prefs(self, **options):
        return Preferences(self.store, self.profile, "home", "one", **options)

    def test_chat_reuses_saved_tags_with_fresh_menu_and_preserves_editor_contract(self):
        with TestClient(create_studio(self.root, vectors=False), base_url="http://localhost",
                        headers={"x-studio": "local"}) as client, \
                patch("planner.MockPlanner.plan", side_effect=AssertionError("must be local")):
            def ask(text, session):
                response = client.post("/api/meal_ordering/chat", json={"text": text, "session": session})
                self.assertEqual(response.status_code, 200, response.text)
                turn = response.json()
                self.assertNotIn("draft", turn["reply"])
                if turn["reply"]["kind"] != "offers":
                    self.assertEqual(turn["trace"]["intent"], "preferences")
                    self.assertEqual(turn["trace"]["tools"], [])
                return turn["reply"]

            self.assertIn("记住了", ask("请帮我记住：我不吃香菜和辣椒，口味偏清淡。", "one")["text"])
            self.assertEqual(ask("我的偏好", "two")["text"], "已保存：不吃香菜、偏好清淡、不吃辣。")
            self.assertEqual(ask("今天有什么好吃的？", "three")["offers"][0]["title"], "时蔬饭")
            ask("请忘掉我不吃辣这件事", "four")
            self.assertEqual(ask("你还记得我的口味吗？", "five")["text"], "已保存：不吃香菜、偏好清淡。")
            ask("把我的饮食偏好改成吃素、怕辣", "six")
            self.assertEqual(ask("我的偏好", "seven")["text"], "已保存：不吃辣、偏好素食。")
            ask("帮我把不吃辣这条偏好删掉", "eight")
            self.assertEqual(ask("我有哪些饮食偏好？", "nine")["text"], "已保存：偏好素食。")
            ask("帮我清空我的偏好", "ten")
            self.assertEqual(ask("我的偏好", "eleven")["text"], "还没有保存饮食偏好。")

    def test_edit_only_removes_requested_items_across_concurrent_chats_and_replays(self):
        first, second = self.prefs(), self.prefs()
        first.command("记住我不吃辣、也不吃芫荽")
        first.commit()
        self.assertEqual(first.read(), ["no_cilantro", "no_chili"])
        remove = "从我的偏好里移除不吃辣"
        first.command(remove)
        self.assertEqual(second.read(), ["no_cilantro", "no_chili"])
        second.command("记住我偏好素食")
        second.commit()
        first.commit()
        self.assertEqual(second.read(), ["no_cilantro", "vegetarian"])
        second.command("记住我不吃辣")
        second.commit()
        replay = self.prefs(replay=True)
        replay.command(remove)
        replay.commit()
        self.assertEqual(first.read(), ["no_cilantro", "no_chili", "vegetarian"])

    def test_saved_vegetarian_filter_reuses_menu_evidence_in_new_chat(self):
        memory = self.prefs()
        memory.command("记住我不吃肉")
        memory.commit()
        rows = [{"title": title} for title in ("香菇滑鸡饭", "咖喱鸡排饭", "清炒杏鲍菇", "三鲜饺子", "蔬菜饭")]
        choices, note = personalize(rows, self.prefs().read())
        self.assertEqual({row["title"] for row in choices}, {"清炒杏鲍菇", "蔬菜饭"})
        self.assertIn("供餐人确认", note)
        memory.command("忘记我不吃肉")
        memory.commit()
        self.assertEqual(personalize(rows, self.prefs().read()), (rows, ""))

    def test_removal_cannot_touch_another_owner(self):
        for profile, community, member in ((self.profile, "home", "two"), (self.profile, "other", "one"),
                                            (load_profile("after_sales"), "home", "one")):
            owner = Preferences(self.store, profile, community, member)
            owner.stage(["no_cilantro"])
            owner.commit()
            me = self.prefs()
            me.stage(["no_cilantro", "light"])
            me.commit()
            me.command("删除我不吃香菜的偏好")
            me.commit()
            self.assertEqual(me.read(), ["light"])
            self.assertEqual(owner.read(), ["no_cilantro"])

    def test_questions_negation_unknowns_and_temporary_filters_do_not_write(self):
        prefs = self.prefs()
        for other in ("我该怎么删除帖子？", "清空购物车", "忘记取餐时间了怎么办？"):
            self.assertIsNone(prefs.command(other))
        prefs.stage(["no_chili", "light"])
        prefs.commit()
        for text in ("帮我忘掉不吃辣好吗", "删除不吃辣？", "先别删掉不吃辣", "不要清空我的偏好",
                     "请记住我今天不吃肉", "请帮我记住我朋友不吃辣", "记住我不吃香菜和花生",
                     "把我的口味改成清淡和少油", "把今晚的口味改成素食", "我不吃香菜也不吃辣",
                     "把我的偏好改成吃素并下单", "删除不吃辣、少盐这两条偏好", "忘记不吃辣再订两份"):
            with self.subTest(text=text):
                prefs.command(text)
                self.assertIsNone(prefs.change)
                prefs.commit()
                self.assertEqual(prefs.read(), ["light", "no_chili"])
