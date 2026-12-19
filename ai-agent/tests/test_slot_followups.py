"""A slot correction must not lose the previous menu date or ranking interval."""
from datetime import date
import unittest
from unittest.mock import Mock

from agentflow import build_flow
from test_flow import Tools


class SlotFollowupsTest(unittest.TestCase):
    def setUp(self):
        self.ctx = Tools()
        for row in self.ctx.menu:
            row["serviceDate"] = "2026-12-03"
        self.ctx.offers = Mock(wraps=self.ctx.offers)
        self.ctx.meal_popularity = Mock(return_value=[{"title": "番茄牛腩饭", "rank": 1}])
        self.flow = build_flow()

    def turn(self, question, memory=None):
        return self.flow.invoke({"text": question, "memory": memory or {}, "context": self.ctx})

    def test_menu_correction_keeps_date_and_only_requested_slot(self):
        previous = self.turn("明天有啥饭可以预订？")["memory"]
        for text, slot in (("就看晚餐，午饭不用了", "dinner"), ("晚饭不看了，改到午餐", "lunch"),
                           ("不要午餐，换成晚饭吧", "dinner"), ("午餐换到晚餐", "dinner")):
            with self.subTest(text=text):
                self.ctx.offers.reset_mock()
                result = self.turn(text, previous)
                self.ctx.offers.assert_called_once_with(day="2026-12-03", slot=slot)
                self.assertEqual(result["reply"]["kind"], "offers")
                self.assertEqual(result["memory"]["menuScope"], {"date": "2026-12-03", "slot": slot})
        self.ctx.meal_popularity.assert_not_called()

    def test_popularity_correction_retains_dates_and_replaces_slot(self):
        previous = self.turn("上周大家最爱吃什么饭")["memory"]
        for question, slot in (("换到午餐呢？", "lunch"), ("就看晚餐，午饭不用了", "dinner"),
                               ("不看晚餐，改为午饭", "lunch"), ("午饭换到晚饭", "dinner"),
                               ("午餐和晚餐都看看吧", None)):
            with self.subTest(question=question):
                self.ctx.meal_popularity.reset_mock()
                result = self.turn(question, previous)
                self.ctx.meal_popularity.assert_called_once_with(date(2026, 11, 23), date(2026, 11, 29), slot)
                self.assertEqual(result["memory"]["mealPopularity"]["slot"], slot)
                previous = result["memory"]
        self.ctx.offers.assert_not_called()

    def test_both_slots_clear_the_previous_filter_and_negation_alone_never_selects_it(self):
        previous = self.turn("明天晚餐有什么菜")["memory"]
        for question in ("午饭和晚饭都要", "晚餐午餐都看看", "晚餐和午餐呢？", "餐次不限"):
            with self.subTest(question=question):
                self.ctx.offers.reset_mock()
                self.turn(question, previous)
                self.ctx.offers.assert_called_once_with(day="2026-12-03", slot=None)
        self.ctx.offers.reset_mock()
        self.assertEqual(self.turn("晚餐不用了", previous)["reply"]["kind"], "clarify")
        self.ctx.offers.assert_not_called()
