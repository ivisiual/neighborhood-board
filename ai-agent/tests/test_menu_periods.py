"""Meal periods outside the Java slot contract must never reuse a previous card."""
import unittest
from datetime import date

from agentflow import build_flow
from agent_profile import load_profile
from test_menu_history import MenuTools
from test_dialogue import play


class MenuPeriods(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.flow = build_flow()

    def setUp(self):
        self.tools = MenuTools()
        self.tools.hits = []
        self.tools.menu = [
            dict(offerId=key, title=title, unitPriceFen=price, serviceDate="2026-12-03",
                 slots=[slot], remainingQty=3)
            for key, title, price, slot in (
                ("veg", "香菇素炒面", 1300, "lunch"),
                ("beef", "番茄牛腩饭", 1800, "lunch"),
                ("night", "番茄牛腩饭", 1700, "dinner"),
            )
        ]
        self.memory = {}

    def ask(self, text):
        self.tools.calls.clear()
        state = self.flow.invoke(dict(text=text, memory=self.memory, context=self.tools))
        self.memory = state["memory"]
        return state["reply"]

    def unavailable(self, question, period="早餐"):
        answer = self.ask(question)
        self.assertEqual(answer["kind"], "text", answer)
        self.assertIn(period, answer["text"])
        self.assertIn("午餐", answer["text"])
        self.assertIn("晚餐", answer["text"])
        self.assertNotIn("管理员", answer["text"])
        self.assertFalse(set(answer) & {"draft", "offers", "actions", "event"})
        self.assertEqual(answer["citations"], [])
        self.assertEqual(self.tools.calls, [])
        self.assertFalse(set(self.memory) & {"historyOffset", "menuTitles", "candidateIds",
                                            "offerId", "qty", "booking", "slot"})
        self.assertNotIn("slot", self.memory.get("menuScope", {}))
        return answer["text"]

    def test_closed_dinner_to_morning_then_accept_specific_alternative(self):
        for phrase in ("明天早上呢", "那明早呢？", "明天上午呢", "明天早上有什么早餐", "明早吃啥",
                       "明天早上八点呢", "明早还有吗", "明天早上有没有饺子"):
            with self.subTest(phrase=phrase):
                self.memory = {}
                dinner = self.ask("今晚有什么饭")
                self.assertIn("截单", dinner["text"])
                self.assertIn("明天", self.unavailable(phrase))
                self.assertEqual(self.memory["menuScope"], {"date": "2026-12-03"})
                self.assertEqual([o["offerId"] for o in self.ask("好啊")["offers"]], ["veg", "beef"])
                self.assertEqual(self.tools.calls, ["offers"])

    def test_explicit_request_without_history_and_one_turn_reference(self):
        for phrase in ("早餐有啥", "早饭吃什么", "有早点吗", "明天早上有粥吗", "明早有什么吃的"):
            with self.subTest(phrase=phrase):
                self.memory = {}
                self.unavailable(phrase)
        self.unavailable("明天的夜宵呢", "夜宵")
        self.assertEqual([o["offerId"] for o in self.ask("看看吧")["offers"]], ["night"])
        self.unavailable("下午茶呢", "下午茶")
        self.ask("今天天气怎么样")
        self.ask("好")
        self.assertNotIn("offers", self.tools.calls)

    def test_ambiguous_afternoon_and_mixed_request(self):
        self.ask("今晚有什么饭")
        self.assertEqual(self.ask("那明天下午呢")["kind"], "clarify")
        self.assertEqual([o["offerId"] for o in self.ask("晚餐呢")["offers"]], ["night"])
        self.unavailable("今晚有夜宵吗", "夜宵")
        self.assertIn("天气", self.unavailable("明早来两份番茄牛腩饭，天气如何"))

    def test_slot_correction_beats_post_vote(self):
        from unittest.mock import patch
        self.ask("今晚15元以内有什么饭")
        self.unavailable("明天早上呢")
        with patch("dialogue.should_search_posts", return_value=True):
            lunch = self.ask("那中午呢")
        self.assertEqual([o["offerId"] for o in lunch["offers"]], ["veg"])
        self.assertEqual(self.tools.calls, ["offers"])

    def test_keep_date_and_budget_but_never_selection(self):
        self.ask("今晚15元以内有什么饭")
        self.unavailable("明天早上呢")
        self.assertEqual([o["offerId"] for o in self.ask("那中午呢")["offers"]], ["veg"])
        self.unavailable("早餐呢")
        self.unavailable("那后天呢")
        self.assertEqual(self.memory["menuScope"]["date"], "2026-12-04")
        self.assertEqual(self.ask("午饭呢")["offers"], [])

    def test_never_quote_a_different_meal(self):
        self.ask("今晚有什么饭")
        self.unavailable("明早来两份番茄牛腩饭")
        self.assertNotIn("draft", self.ask("两份"))
        self.ask("明天晚餐有什么饭")
        self.ask("帮我订番茄牛腩饭")
        self.assertIn("offerId", self.memory)
        self.unavailable("改成明天早上，两份")
        self.assertNotIn("draft", self.ask("第一个"))
        self.memory = {"draftId": "keep"}
        self.unavailable("帮我订一份明天的早餐")
        self.assertEqual(self.memory["draftId"], "keep")

    def test_past_and_invalid_date(self):
        self.unavailable("12月1日早饭吃什么")
        self.assertIn("2026-12-01", self.ask("那晚饭呢")["text"])
        self.assertEqual(self.tools.calls, ["2026-12-01"])
        self.assertEqual(self.ask("12月32号早餐有什么")["kind"], "clarify")

    def test_repeat_offers_post_search_only_on_consent(self):
        rows = [dict(postId="p1", title="早饭拼单", body="自制豆浆", state="open",
                     category="group", createdAt="2026-12-01T08:00:00+08:00")]

        def posts(*, history, since):
            self.tools.calls.append(("posts", history, since))
            return rows

        self.tools.visible_posts = posts
        self.ask("今晚有什么饭")
        self.unavailable("明天早上呢")
        self.assertIn("帖子", self.unavailable("明天早上有什么早餐"))
        result = self.ask("好，帮我找找")
        self.assertEqual(self.tools.calls, [("posts", True, date(2026, 11, 26))])
        self.assertEqual([ref["postId"] for ref in result["postReferences"]], ["p1"])
        self.assertNotIn("offers", result)
        self.assertIn("原帖", result["text"])
        rows.clear()
        result = self.ask("那过去十天呢")
        self.assertEqual(self.tools.calls, [("posts", True, date(2026, 11, 23))])
        self.assertNotIn("postReferences", result)
        self.assertIn("早餐", result["text"])
        for phrase in ("有人卖早餐吗", "帮我找早餐的帖子", "最近有人发过早餐帖吗"):
            with self.subTest(phrase=phrase):
                self.assertIn("早餐", self.ask(phrase)["text"])
                self.assertEqual(self.tools.calls[0][0], "posts")

    def test_reselect_without_date_and_decline(self):
        self.tools.menu.append(dict(self.tools.menu[0], offerId="later", serviceDate="2026-12-04"))
        for phrase in ("那就午餐吧", "那中午有什么菜", "午餐吃什么", "好的，看看", "早餐改成午餐"):
            with self.subTest(phrase=phrase):
                self.memory = {}
                self.unavailable("明天早饭呢")
                self.assertEqual([o["offerId"] for o in self.ask(phrase)["offers"]], ["veg", "beef"])
        self.unavailable("明天早饭呢")
        self.unavailable("15块以内呢")
        self.assertEqual([o["offerId"] for o in self.ask("好")["offers"]], ["veg"])
        self.unavailable("早餐呢")
        self.ask("那就算了")
        self.assertEqual(self.memory, {})
        self.ask("好")
        self.assertNotIn("offers", self.tools.calls)

    def test_other_topics_and_profiles(self):
        for text, tool in (("早上好", None), ("明早去广州的高铁", None),
                           ("明天早上会下雨吗", None), ("早餐有什么规定", "search"),
                           ("明早能不能取餐", "search"), ("查我的早餐订单", "orders"),
                           ("邻居的早餐订单", None)):
            self.ask("今晚有什么饭")
            with self.subTest(text=text):
                answer = self.ask(text)
                self.assertNotIn("要看看", answer["text"])
                self.assertEqual(self.tools.calls, [tool] if tool else [])
        self.tools.visible_posts = lambda *a, **kw: []
        self.assertIn("帖子", self.ask("邻居发过早餐拼单吗")["text"])
        turn, = play("after_sales", [{"text": "明天早上有什么早餐"}])
        self.assertNotIn("午餐", turn["body"]["text"])

    def test_session_isolation_through_http(self):
        turns = play("meal_ordering", [{"text": "今晚有什么饭"}, {"text": "明早呢"},
                                       {"conversation": "unrelated", "text": "好"},
                                       {"text": "可以"}])
        self.assertTrue(all(t["status"] == 200 for t in turns))
        self.assertEqual(turns[1]["tools"], [])
        self.assertNotIn("actions", turns[1]["body"])
        self.assertNotIn("offers", turns[2]["tools"])
        self.assertEqual(turns[3]["tools"], ["offers"])

    def test_menu_only_profile_cannot_offer_cross_skill_lookup(self):
        profile = load_profile("meal_ordering")
        profile.skills = ("search_offers",)
        profile.workflows = ()
        turns = play(profile, [{"text": text} for text in ("早餐有吗", "早饭呢", "好")])
        self.assertNotIn("帖子", turns[1]["body"]["text"])
        self.assertEqual([t["tools"] for t in turns], [[], [], ["offers"]])
