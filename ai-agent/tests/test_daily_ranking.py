"""Natural daily ranking requests must stay independent of booking and rule lookup."""
from datetime import date, timedelta
from unittest import TestCase
from unittest.mock import Mock

from agentflow import build_flow
from meal_popularity import popularity_route
from test_flow import Tools


TODAY = date(2026, 12, 2)  # Wednesday


class DailyRankTest(TestCase):
    def setUp(self):
        self.flow = build_flow()
        self.ctx = Tools()
        self.ctx.visible_posts = Mock(return_value=[])
        self.ctx.meal_popularity = Mock(return_value=[{"title": "青菜饭", "rank": 1}])
        self.ctx.menu_history = Mock(return_value=[])
        self.memory = {}

    def turn(self, text):
        result = self.flow.invoke({"text": text, "memory": self.memory, "context": self.ctx})
        self.memory = result["memory"]
        self.assertNotIn("draft", result["reply"])
        return result["reply"]

    def test_stop_booking_then_ask_for_sales(self):
        self.turn("今晚想订番茄牛腩饭")
        self.assert_rank("不订那两份了，我要看昨天的销量", -1)
        self.assertNotIn("offerId", self.memory)
        self.turn("两份")

    def assert_rank(self, text, days, slot=None, end=None):
        self.ctx.meal_popularity.reset_mock()
        answer = self.turn(text)
        start_day = TODAY + timedelta(days=days)
        end_day = start_day if end is None else TODAY + timedelta(days=end)
        self.ctx.meal_popularity.assert_called_once_with(start_day, end_day, slot)
        self.assertIn("第 1 名 · 青菜饭", answer["text"])
        self.assertNotIn("candidateIds", self.memory)

    def test_bare_sales_chart_and_colloquial_purchase_requests(self):
        for text, start, end, slot in [
            ("销量排行", -6, 0, None),
            ("销量榜前3名", -6, 0, None),
            ("今天按销量排个序", 0, 0, None),
            ("昨日销量冠军", -1, -1, None),
            ("日销量排行", 0, 0, None),
            ("每天的销量榜", 0, 0, None),
            ("前一天的销量榜", -1, -1, None),
            ("今天的销量榜", 0, 0, None),
            ("小区昨天的销售排行榜给我看下", -1, -1, None),
            ("近一周人气榜", -6, 0, None),
            ("昨天午饭什么订的人多？", -1, -1, "lunch"),
            ("今天哪道菜大家点得多呀", 0, 0, None),
            ("昨天哪款预订的人比较多？", -1, -1, None),
            ("这两天小区什么最多人下单", -1, 0, None),
            ("今天大家最爱下单什么", 0, 0, None),
            ("今天小区畅销榜前三", 0, 0, None),
            ("前晚大家吃得最多的有啥", -2, -2, "dinner"),
            ("上周五热销饭菜排行榜", -5, -5, None),
            ("12月1号销量榜", -1, -1, None),
            ("前天到昨天的销量前三", -2, -1, None),
        ]:
            with self.subTest(text=text):
                self.memory = {}
                self.assert_rank(text, start, slot, end)
        self.ctx.visible_posts.assert_not_called()
        self.ctx.menu_history.assert_not_called()
        self.assertEqual(self.ctx.calls, [])

    def test_opening_a_named_daily_chart_resets_the_old_slot(self):
        self.assert_rank("昨天什么吃的卖的比较好", -1)
        self.assert_rank("那晚饭呢", -1, "dinner")
        self.assert_rank("再往前一天", -2, "dinner")
        self.assert_rank("今天销量日榜", 0)
        self.assert_rank("那中午呢", 0, "lunch")
        self.assert_rank("同样条件查昨天的销量榜", -1, "lunch")
        self.assert_rank("今天的销量榜", 0)

    def test_edit_one_dimension_at_a_time_and_correct_ambiguous_day(self):
        self.assert_rank("昨天中午哪个点的最多", -1, "lunch")
        self.assert_rank("再往前一天", -2, "lunch")
        self.assert_rank("那晚饭呢", -2, "dinner")
        self.assert_rank("后一天呢？", -1, "dinner")
        self.assert_rank("那全天呢", -1)
        self.assert_rank("换到上周日晚餐", -3, "dinner")
        self.ctx.meal_popularity.reset_mock()
        self.assertEqual(self.turn("换一天")["kind"], "clarify")
        self.ctx.meal_popularity.assert_not_called()
        self.assert_rank("那就前天", -2, "dinner")

    def test_change_topic_prevents_ranking_from_contaminating_personal_history(self):
        for text in ("我昨天点的都有什么菜", "我昨天点了啥", "昨天我买了几份餐",
                     "查我昨天订的饭", "我这周下过哪些单", "我今天点了什么餐"):
            with self.subTest(text=text):
                self.assert_rank("今天的热销榜", 0)
                self.ctx.calls.clear()
                self.ctx.meal_popularity.reset_mock()
                self.assertEqual(self.turn(text)["kind"], "orders")
                self.assertEqual(self.ctx.calls, ["orders"])
                self.assertNotIn("mealPopularity", self.memory)
                self.ctx.meal_popularity.assert_not_called()

    def test_daily_breakdown_never_becomes_an_aggregate_or_loses_the_slot(self):
        self.assertEqual(self.turn("前天到今天每天午饭的销量榜")["kind"], "clarify")
        self.ctx.meal_popularity.assert_not_called()
        self.assert_rank("昨天呢", -1, "lunch")
        self.assert_rank("查前天的热度", -2, "lunch")

    def test_shifts_apply_to_the_last_result_after_a_slot_or_day_edit(self):
        self.assert_rank("今天中午什么菜最受欢迎呀", 0, "lunch")
        self.assert_rank("按同样条件改查昨天的", -1, "lunch")
        self.assert_rank("其他条件不变，看前天", -2, "lunch")
        self.assert_rank("今儿晚上哪道菜卖得最好", 0, "dinner")
        self.assert_rank("换成中午的看看", 0, "lunch")
        self.assert_rank("往前挪一天呢", -1, "lunch")
        self.assert_rank("向前移动２天，看晚饭", -3, "dinner")
        self.assert_rank("那往后推两天", -1, "dinner")
        self.ctx.visible_posts.assert_not_called()
        self.assertEqual(self.ctx.calls, [])

    def test_shifts_preserve_range_and_block_future_or_conflicting_requests(self):
        self.assert_rank("前两天晚饭销量榜", -1, "dinner", 0)
        self.assert_rank("整段往前挪两天", -3, "dinner", -2)
        self.ctx.meal_popularity.reset_mock()
        for text in ("再往后3天", "前一天", "再往前0天", "往前一天再往后一天", "昨天再往前一天"):
            with self.subTest(text=text):
                self.assertEqual(self.turn(text)["kind"], "clarify")
                self.ctx.meal_popularity.assert_not_called()
        self.assert_rank("往后两天", -1, "dinner", 0)
        self.ctx.meal_popularity.reset_mock()
        self.assertEqual(self.turn("同样条件查昨天我点了啥")["kind"], "orders")
        self.ctx.meal_popularity.assert_not_called()

    def test_reject_buyer_inquiries_without_reading_other_tools(self):
        for text in ("昨天饭菜销量看下订单名单", "帮我把下单人的名字列出来", "昨天都有谁下单", "是谁买的",
                     "昨天下单最多的住户", "昨天下单量最高的是哪个人"):
            with self.subTest(text=text):
                self.assert_rank("昨天的销售榜", -1)
                self.ctx.meal_popularity.reset_mock()
                self.assertEqual(self.turn(text)["kind"], "fallback")
                self.ctx.meal_popularity.assert_not_called()
        self.ctx.visible_posts.assert_not_called()
        self.assertEqual(self.ctx.calls, [])

    def test_avoid_ambiguous_unrelated_negated_or_non_aggregate_requests(self):
        for text in ("昨天什么卖的比较好", "手机销量榜", "游戏人气榜", "最近哪个最火",
                     "我想点火锅套餐", "我想点多一份青菜饭",
                     "小区转租排行榜", "午餐最多能订几份", "订了的人多吗，怎么退款",
                     "昨天哪个二手饭盒卖得好", "我的订单量", "附近饭店销量排行", "怎么发热卖餐食帖"):
            with self.subTest(text=text):
                self.assertIsNone(popularity_route(text, None, {}, self.ctx))
        self.assert_rank("昨天的销量榜", -1)
        self.assertEqual(self.turn("不看销量了，今天还有什么饭能订")["kind"], "offers")
        self.assertNotIn("mealPopularity", self.memory)
        self.assertEqual(self.ctx.calls, ["offers"])

    def test_future_or_invalid_period_never_defaults_to_week(self):
        for text in ("明天销量榜", "昨天到前天的销量排行", "2月30号销量榜", "本周五销量榜", "下周销量榜",
                     "过去一周每天的销售榜"):
            with self.subTest(text=text):
                self.memory = {}
                self.assertEqual(self.turn(text)["kind"], "clarify")
        self.ctx.meal_popularity.assert_not_called()
