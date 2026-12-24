"""A serving counted with 个 must be an order, not an ordinal or a headcount."""
import unittest

from agentflow import build_flow
from planner import quantity
from tests.test_flow import Tools


class BookingQuantityTest(unittest.TestCase):
    def setUp(self):
        self.flow = build_flow()

    def order(self, text):
        ctx = Tools()
        ctx.menu[0].update(title="清淡丝瓜鸡蛋面", serviceDate="2026-12-03")
        result = self.flow.invoke({"text": text, "memory": {}, "context": ctx})
        return result["reply"], ctx.calls

    def test_colloquial_count_creates_one_quote_on_the_requested_day(self):
        for text, qty in (("帮我预订一个清淡丝瓜鸡蛋面 明天晚上要", 1),
                          ("明晚帮我订 2 个清淡丝瓜鸡蛋面", 2),
                          ("我要两个清淡丝瓜鸡蛋面，明天晚餐", 2),
                          ("帮我预订明天晚上一个清淡丝瓜鸡蛋面", 1),
                          ("明晚帮我订清淡丝瓜鸡蛋面一个", 1),
                          ("给我订明天晚上的清淡丝瓜鸡蛋面一份", 1),
                          ("明晚帮我预订两个清淡丝瓜鸡蛋面，改成一个", 1),
                          ("明天晚上来三个清淡丝瓜鸡蛋面", 3)):
            with self.subTest(text=text):
                answer, calls = self.order(text)
                self.assertEqual(answer["kind"], "draft", answer)
                self.assertEqual(calls, ["offers", ("draft", "m1", "dinner", qty)])

    def test_do_not_infer_servings_from_choices_times_prices_or_people(self):
        for text in ("我要第一个", "第二个多少钱", "这两个价格差多少", "帮我订一个月的晚餐",
                     "帮我订一个小时后的晚餐", "我要两个人的晚餐", "我一个人，明晚帮我订面",
                     "选一个", "帮我订明天18点的晚餐", "我要一个选项", "我要一个20元以内的"):
            with self.subTest(text=text):
                self.assertIsNone(quantity(text))
        self.assertEqual(quantity("第二个，帮我订三个"), 3)
        self.assertEqual(quantity("帮我订两个人吃的一份晚餐"), 1)

    def test_unsupported_counts_and_uncertain_requests_do_not_create_quotes(self):
        for token in ("零", "-1", "1.5", "半", "六", "12", "一个还是两"):
            with self.subTest(token=token):
                answer, calls = self.order(f"明晚帮我预订{token}个清淡丝瓜鸡蛋面")
                self.assertEqual(answer["kind"], "clarify", answer)
                self.assertFalse(any(isinstance(c, tuple) for c in calls))
