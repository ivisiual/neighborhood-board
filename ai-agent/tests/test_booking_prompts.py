"""A short answer belongs to the last booking question, never a generic search."""
import tempfile
import unittest
from unittest.mock import Mock, patch

from agentflow import build_flow
from test_dialogue import play
from test_flow import Tools

NOODLES = "清淡丝瓜鸡蛋面"
DIRECT = "帮我预订一个清淡丝瓜鸡蛋面 明天晚上要"
ASK = "帮我预订清淡丝瓜鸡蛋面 明天晚上要"


class BookingPrompts(unittest.TestCase):
    def setUp(self):
        self.flow = build_flow()
        self.ctx = Tools()
        self.ctx.menu[0]["title"] = NOODLES
        for row in self.ctx.menu:
            row["serviceDate"] = "2026-12-03"
        self.ctx.offers = Mock(wraps=self.ctx.offers)
        self.ctx.visible_posts = Mock(return_value=[])
        self.memory = {}

    def turn(self, text):
        result = self.flow.invoke(dict(text=text, memory=self.memory, context=self.ctx))
        self.memory = result["memory"]
        return result["reply"]

    def check_card(self, reply, qty, dish="m1", slot="dinner"):
        self.assertEqual(reply["kind"], "draft", reply)
        card = reply["draft"]
        self.assertEqual((card["offerId"], card["slot"], card["qty"]), (dish, slot, qty))
        self.ctx.offers.assert_called_with(day="2026-12-03", slot=slot)

    def test_direct_then_number_never_duplicates_the_quote(self):
        self.check_card(self.turn(DIRECT), 1)
        self.assertNotIn("draft", self.turn("1"))
        self.assertEqual(self.ctx.calls, ["offers", ("draft", "m1", "dinner", 1)])
        self.ctx.visible_posts.assert_not_called()

    def test_short_count_before_post_classifier_or_planner(self):
        first = self.turn(ASK)
        self.assertIn("几份", first["text"])
        pending = self.memory
        with patch("agentflow.post_request", side_effect=AssertionError("wrong topic")), \
             patch("planner.MockPlanner.plan", side_effect=AssertionError("model unnecessary")):
            for text, n in (("1", 1), ("一", 1), ("２", 2), ("两个", 2), ("来两碗吧", 2),
                            ("那就3", 3), ("一份就行", 1), ("给我2份", 2), ("改成 4", 4),
                            ("嗯，1份", 1), ("一个就好了", 1), ("一份，谢谢", 1)):
                with self.subTest(text=text):
                    self.memory = pending
                    self.check_card(self.turn(text), n)
        self.ctx.visible_posts.assert_not_called()

    def test_stages_choose_by_position_then_meal_then_portions(self):
        self.assertIn("菜品", self.turn("帮我预订明天的餐")["text"])
        self.assertIn("午餐", self.turn("1")["text"])
        self.assertIn("几份", self.turn("晚上")["text"])
        self.check_card(self.turn("2"), 2)

    def test_numeric_choice_preserves_quantity_and_original_order(self):
        first = self.turn("帮我订明晚两份")
        self.assertEqual(len(first["offers"]), 2)
        self.ctx.menu.reverse()
        self.assertEqual(self.turn("3")["kind"], "clarify")
        self.check_card(self.turn("1"), 2)

    def test_invalid_count_and_inventory_recovery(self):
        self.turn(ASK)
        self.ctx.menu[0]["remainingQty"] = 2
        for text in ("0", "-1", "1.5", "6", "3"):
            with self.subTest(text=text):
                self.assertEqual(self.turn(text)["kind"], "clarify")
                self.assertFalse(any(isinstance(c, tuple) for c in self.ctx.calls))
        self.check_card(self.turn("2"), 2)

    def test_removed_offer_never_replaced_by_other_row(self):
        self.turn(ASK)
        self.ctx.menu[0]["offerId"] = "replacement"
        self.assertNotIn("draft", self.turn("1"))
        self.assertFalse(any(isinstance(c, tuple) for c in self.ctx.calls))

    def test_changed_meal_and_dish_are_not_the_old_choice(self):
        self.turn(ASK)
        self.check_card(self.turn("改成午餐，2份"), 2, slot="lunch")
        self.turn(ASK)
        self.check_card(self.turn("换成青菜饭两份"), 2, dish="m2")

    def test_inquire_then_resume_only_with_explicit_servings(self):
        for question, answer in (("两份多少钱", "36.00"), ("有两份吗", "7 份")):
            with self.subTest(question=question):
                self.memory = {}
                self.turn(ASK)
                detail = self.turn(question)
                self.assertEqual(detail["kind"], "offers")
                self.assertEqual([item["title"] for item in detail["offers"]], [NOODLES])
                self.assertIn(answer, detail["text"])
                self.ctx.offers.assert_called_with(day="2026-12-03", slot="dinner")
                self.check_card(self.turn("给我两份"), 2)

    def test_choice_then_slot_is_not_an_implicit_quantity(self):
        self.assertIn("午餐", self.turn("帮我订明天的清淡丝瓜鸡蛋面")["text"])
        self.assertEqual(self.turn("1")["kind"], "clarify")
        self.assertIn("几份", self.turn("晚餐")["text"])
        self.check_card(self.turn("一"), 1)

    def test_quantity_does_not_follow_an_unavailable_switch(self):
        self.turn(ASK)
        self.assertNotIn("draft", self.turn("换成牛肉面两份"))
        self.assertFalse(any(isinstance(c, tuple) for c in self.ctx.calls))

    def test_correcting_amount_after_switch_never_restores_old_dish(self):
        for change in ("换成青菜饭六份", "给我换成青菜饭0个", "改成青菜饭半碗"):
            with self.subTest(change=change):
                self.memory = {}
                self.turn(ASK)
                self.assertEqual(self.turn(change)["kind"], "clarify")
                self.check_card(self.turn("1"), 1, dish="m2")
        self.turn(ASK)
        self.assertNotIn("draft", self.turn("换成牛肉面0份"))
        self.assertNotIn("offerId", self.memory)
        self.assertNotIn("draft", self.turn("1"))

    def test_switch_with_colloquial_units(self):
        for change in ("改成青菜饭两个", "给我换成青菜饭两份"):
            with self.subTest(change=change):
                self.memory = {}
                self.turn(ASK)
                self.check_card(self.turn(change), 2, dish="m2")

    def test_question_with_quantity_and_confirmations_do_not_reserve(self):
        for text in ("晚餐 1 份多少钱", "两碗够吗", "1？", "1份还是2份", "1份，不订了"):
            with self.subTest(text=text):
                self.memory = {}
                self.turn(ASK)
                self.assertNotIn("draft", self.turn(text))
        self.assertFalse(any(isinstance(c, tuple) for c in self.ctx.calls))

    def test_abandon_discards_the_pending_selection(self):
        for stop in ("先不用了", "暂时不订", "不订了", "不用了，谢谢", "取消，看看我的订单"):
            with self.subTest(stop=stop):
                self.turn(ASK)
                self.turn(stop)
                self.assertNotIn("booking", self.memory)
                self.assertNotIn("draft", self.turn("1"))
                self.assertNotIn("draft", self.turn("一份"))

    def test_interruption_number_or_question_cannot_create_a_quote(self):
        for text in ("查查最近的闲置", "怎么取消订单", "一份多少钱", "1份可以吗？", "一个月", "1号楼"):
            with self.subTest(text=text):
                self.memory = {}
                self.turn(ASK)
                self.assertNotIn("draft", self.turn(text))
                self.assertNotIn("draft", self.turn("1"))
        self.assertFalse(any(isinstance(c, tuple) for c in self.ctx.calls))

    def test_session_isolation_and_replay_at_turn_endpoint(self):
        with tempfile.TemporaryDirectory() as directory:
            pending, other, quote, retry = play("meal_ordering", [
                {"text": "帮我订晚餐番茄牛腩饭"}, {"text": "1", "conversation": "other"},
                {"text": "1", "message": "count"}, {"text": "1", "message": "count"},
            ], directory)
        self.assertEqual(pending["body"]["kind"], "clarify")
        self.assertNotIn("draft", other["body"])
        self.assertEqual(quote["tools"], ["offers", "create_draft"])
        self.assertEqual(quote["body"]["draft"]["qty"], 1)
        self.assertEqual(quote["body"]["draft"], retry["body"]["draft"])
