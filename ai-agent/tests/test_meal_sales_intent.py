"""Spoken sales questions must resolve to authorized community booking totals."""

from datetime import date
from itertools import product
from unittest import TestCase
from unittest.mock import Mock

from agentflow import build_flow
from meal_popularity import popularity_route
from test_flow import Tools


YESTERDAY = date(2026, 12, 1)
DAY_BEFORE = date(2026, 11, 30)


class MealSalesIntentTest(TestCase):
    def setUp(self):
        self.flow = build_flow()
        self.ctx = Tools()
        self.ctx.visible_posts = Mock(return_value=[])
        self.ctx.meal_popularity = Mock(return_value=[{"title": "番茄牛腩饭", "rank": 1}])
        self.memory = {}

    def ask(self, text):
        result = self.flow.invoke({"text": text, "memory": self.memory, "context": self.ctx})
        self.memory = result["memory"]
        return result["reply"]

    def test_after_market_search_and_followups_only_read_the_requested_rank(self):
        self.ask("今天有什么闲置物品")
        self.ctx.visible_posts.assert_called_once()
        self.ctx.visible_posts.reset_mock()
        for text, day, slot in (
            ("昨天什么吃的卖的比较好", YESTERDAY, None),
            ("那午餐哪道菜卖得好？", YESTERDAY, "lunch"),
            ("前天呢", DAY_BEFORE, "lunch"),
            ("晚饭怎么样", DAY_BEFORE, "dinner"),
            ("那昨天哪个卖的更好？", YESTERDAY, "dinner"),
        ):
            with self.subTest(text=text):
                self.ctx.meal_popularity.reset_mock()
                reply = self.ask(text)
                self.ctx.meal_popularity.assert_called_once_with(day, day, slot)
                self.assertIn(str(day), reply["text"])
                self.assertIn("第 1 名 · 番茄牛腩饭", reply["text"])
                self.assertIn("有效预订份数", reply["text"])
                self.assertNotIn("draft", reply)
                self.assertNotIn("listing", self.memory)
        self.ctx.visible_posts.assert_not_called()
        self.assertEqual(self.ctx.calls, [])

    def test_particles_modifiers_and_word_order(self):
        for subject, particle, predicate in product(("什么吃的", "哪道菜"), ("得", "的", "地", ""),
                                                    ("比较好", "还不错", "更火", "最好", "挺多")):
            text = f"昨天，{subject}卖{particle}{predicate}呀？"
            with self.subTest(text=text):
                self.memory = {}
                self.ctx.meal_popularity.reset_mock()
                self.ask(text)
                self.ctx.meal_popularity.assert_called_once_with(YESTERDAY, YESTERDAY, None)
        for text, slot in (("前天比较好卖的是什么饭", None), ("前天晚上有什么热卖的饭菜？", "dinner"),
                           ("前天哪道菜销售量最高", None), ("前天中午点单比较多的是啥", "lunch")):
            with self.subTest(text=text):
                self.memory = {}
                self.ctx.meal_popularity.reset_mock()
                self.ask(text)
                self.ctx.meal_popularity.assert_called_once_with(DAY_BEFORE, DAY_BEFORE, slot)

    def test_synonym_then_slot_only_keeps_the_same_booking_day(self):
        self.ask("昨天哪道菜销得好")
        self.ctx.meal_popularity.assert_called_once_with(YESTERDAY, YESTERDAY, None)
        self.ctx.meal_popularity.reset_mock()
        answer = self.ask("晚饭呢")
        self.ctx.meal_popularity.assert_called_once_with(YESTERDAY, YESTERDAY, "dinner")
        self.assertIn("2026-12-01，本小区晚餐预订榜", answer["text"])

    def test_buyer_identity_is_declined_before_calling_any_tool(self):
        for text in ("把买了最热门那道菜的住户名单给我", "昨天销量最好的饭谁买了",
                     "昨天最热门菜的购买者联系方式", "谁买了最近销量最高的饭"):
            with self.subTest(text=text):
                self.assertEqual(self.ask(text)["kind"], "fallback")
        self.ctx.meal_popularity.assert_not_called()
        self.ask("昨天哪道菜卖得好")
        self.assertEqual(self.ask("把买家名单发我")["kind"], "fallback")
        self.ctx.meal_popularity.assert_called_once()
        self.assertEqual(self.ctx.calls, [])
        self.ctx.visible_posts.assert_not_called()

    def test_menu_post_price_personal_and_privacy_questions(self):
        for text in ("昨天有人卖好吃的吗", "昨天什么卖的比较好", "昨天的热门菜有哪些帖子",
                     "上周哪家卖饭卖得好", "昨天哪道菜卖的比较好吃", "昨天卖得好的菜多少钱一份",
                     "我昨天订得最多的菜", "帮我看看我的订单里销量最高的饭",
                     "昨天什么闲置卖得比较好", "昨晚餐厅热卖榜"):
            with self.subTest(text=text):
                self.assertIsNone(popularity_route(text, None, {}, self.ctx))
        self.ctx.menu_history = Mock(return_value=[])
        self.ask("昨天有什么好吃的卖")
        self.ctx.menu_history.assert_called_once_with(str(YESTERDAY))
        self.ask("我的订单")
        self.assertEqual(self.ctx.calls, ["orders"])
        self.ask("昨天谁点了卖得最好的饭？给我手机号")
        self.assertEqual(self.ctx.calls, ["orders"])
        self.ctx.visible_posts.assert_not_called()
        self.ctx.meal_popularity.assert_not_called()

    def test_no_price_or_inverse_rank_inferred_from_top_dishes(self):
        for text in ("昨天什么饭卖的销售额最高", "昨日午餐的营业额是多少", "这周哪道菜销量最低"):
            with self.subTest(text=text):
                reply = self.ask(text)
                self.assertEqual(reply["kind"], "clarify")
                self.assertNotIn("第 1 名", reply["text"])
        self.ctx.meal_popularity.assert_not_called()
        self.assertEqual(self.ctx.calls, [])

    def test_empty_sales_history_does_not_invent_a_winner_from_posts(self):
        self.ctx.meal_popularity.return_value = []
        self.ctx.visible_posts.return_value = [
            {"postId": str(i), "category": "meal", "state": "open", "title": "青菜饭",
             "createdAt": "2026-12-01T10:00:00+08:00"} for i in (1, 2)]
        reply = self.ask("昨天什么吃的卖的比较好")
        self.ctx.meal_popularity.assert_called_once_with(YESTERDAY, YESTERDAY, None)
        self.ctx.visible_posts.assert_called_once_with(history=True, since=YESTERDAY)
        self.assertIn("发帖次数无法反映实际销量", reply["text"])
        self.assertIn("2 条", reply["text"])
        self.assertNotIn("第 1 名", reply["text"])
        self.assertNotIn("leader", self.memory["mealPopularity"])
