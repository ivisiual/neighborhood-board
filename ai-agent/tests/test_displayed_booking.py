"""Follow real menu and booking cards through the graph, independent of the planner."""
import unittest
from datetime import date
from tempfile import TemporaryDirectory
from unittest.mock import Mock, call, patch

from agentflow import build_flow
from planner import MockPlanner, ModelUnavailable, Plan
from test_dialogue import play
from test_flow import Tools


TITLE = "清淡丝瓜鸡蛋面"
DAY = "2026-12-25"


class DisplayedBookingTest(unittest.TestCase):
    def setUp(self):
        self.planner = MockPlanner()
        self.flow = build_flow(self.planner)
        self.ctx = Tools()
        self.ctx.today = lambda: date(2026, 12, 24)
        self.ctx.menu[0].update(title=TITLE, unitPriceFen=1400, remainingQty=6)
        for item in self.ctx.menu:
            item.update(serviceDate=DAY, slots=["dinner"])
        self.ctx.offers = Mock(wraps=self.ctx.offers)
        self.ctx.visible_posts = Mock(return_value=[])
        self.ctx.create_draft = Mock(side_effect=self.quote)
        self.memory = {}

    def quote(self, offer_id, slot, qty):
        row = next(item for item in self.ctx.menu if item["offerId"] == offer_id)
        return {**row, "draftId": "d1", "slot": slot, "qty": qty, "totalFen": row["unitPriceFen"] * qty}

    def turn(self, text):
        result = self.flow.invoke({"text": text, "context": self.ctx, "memory": self.memory})
        self.memory = result["memory"]
        return result["reply"]

    def test_full_name_then_number_bypasses_planner_and_post_classifier(self):
        menu = self.turn("明晚有什么饭")
        self.assertEqual(menu["offers"][0]["title"], TITLE)
        before = self.memory
        self.ctx.menu.reverse()
        with patch("agentflow.post_request", side_effect=AssertionError("not a post")), \
                patch.object(self.planner, "plan", side_effect=ModelUnavailable()) as planner:
            for phrase in ("我要", "就要", "我选", "", "那我就要", "我想要", "来个", "我要订"):
                with self.subTest(phrase=phrase):
                    self.memory = before
                    self.ctx.offers.reset_mock()
                    self.ctx.create_draft.reset_mock()
                    ask = self.turn(phrase + TITLE)
                    self.assertEqual(ask["kind"], "clarify", ask)
                    self.assertIn("几份", ask["text"])
                    self.assertNotIn("午餐还是晚餐", ask["text"])
                    self.ctx.create_draft.assert_not_called()
                    draft = self.turn("1")["draft"]
                    self.assertEqual((draft["title"], draft["serviceDate"], draft["totalFen"]), (TITLE, DAY, 1400))
                    self.assertEqual(self.ctx.offers.call_args_list, [call(day=DAY, slot="dinner")] * 2)
                    self.ctx.create_draft.assert_called_once_with("m1", "dinner", 1)
                    self.assertEqual(self.memory, {"draftId": "d1"})
            planner.assert_not_called()

    def test_booking_choices_keep_known_quantity_and_ask_only_missing_slot(self):
        self.ctx.menu[0].update(title="菌菇烩时蔬", slots=["lunch", "dinner"])
        choices = self.turn("帮我订明天两份")
        self.assertEqual(len(choices["offers"]), 2)
        with patch.object(self.planner, "plan", return_value=Plan(intent="decline")):
            ask = self.turn("我选菌菇烩时蔬")
            self.assertIn("午餐还是晚餐", ask["text"])
            self.ctx.create_draft.assert_not_called()
            self.assertEqual(self.turn("晚餐")["draft"]["qty"], 2)
            self.ctx.create_draft.assert_called_once_with("m1", "dinner", 2)

    def test_card_binds_day_slot_and_title_even_without_a_menu_scope(self):
        self.ctx.menu[0]["title"] = "一份阳光（双拼）"
        self.turn("查看全部菜单")
        self.ctx.menu.insert(0, dict(self.ctx.menu[0], offerId="new"))
        self.assertIn("几份", self.turn("我要一份阳光（双拼）")["text"])
        self.ctx.offers.assert_called_with(day=DAY, slot="dinner")
        self.ctx.menu[1]["unitPriceFen"] = 1600
        self.assertEqual(self.turn("1")["draft"]["totalFen"], 1600)
        self.ctx.create_draft.assert_called_once_with("m1", "dinner", 1)

    def test_same_title_on_two_cards_requires_choice_before_portions(self):
        self.ctx.menu[1].update(title=TITLE, unitPriceFen=1500)
        self.turn("明晚有什么饭")
        self.ctx.menu.reverse()
        choice = self.turn(TITLE)
        self.assertEqual([row["offerId"] for row in choice["offers"]], ["m1", "m2"])
        self.assertIn("几份", self.turn("2")["text"])
        self.ctx.create_draft.assert_not_called()
        self.assertEqual(self.turn("1")["draft"]["totalFen"], 1500)
        self.ctx.create_draft.assert_called_once_with("m2", "dinner", 1)

    def test_stale_card_at_either_step_never_selects_a_replacement(self):
        initial = self.ctx.menu[0].copy()
        for change in (dict(title="香菜牛肉粥"), dict(offerId="replacement"), dict(remainingQty=0),
                       dict(slots=["lunch"]), dict(serviceDate="2026-12-26"),
                       dict(cutoffAt="2000-01-01T00:00:00+08:00")):
            for before_name in (True, False):
                with self.subTest(change=change, before_name=before_name):
                    self.memory = {}
                    self.ctx.menu[0] = initial.copy()
                    self.turn("查看全部菜单")
                    if not before_name:
                        self.assertIn("几份", self.turn("我要" + TITLE)["text"])
                    self.ctx.menu[0].update(change)
                    answer = self.turn("我要" + TITLE if before_name else "1")
                    self.assertNotIn("draft", answer)
                    self.assertNotIn("offerId", self.memory)
                    self.assertNotIn("bookingPrompt", self.memory)
                    self.assertNotIn("draft", self.turn("1"))
                    self.ctx.create_draft.assert_not_called()

    def test_weak_or_negative_mentions_never_arm_a_number(self):
        self.turn("明晚有什么饭")
        before = self.memory
        with patch.object(self.planner, "plan", return_value=Plan(intent="book")):
            for phrase in ("我不要", "我不选", "我不吃", "我想问", "我在考虑", "我不想要", "先别订"):
                with self.subTest(phrase=phrase):
                    self.memory = before
                    self.assertNotIn("draft", self.turn(phrase + TITLE))
                    self.assertNotIn("bookingPrompt", self.memory)
                    self.assertNotIn("draft", self.turn("1"))
            self.ctx.create_draft.assert_not_called()

    def test_read_only_questions_and_topic_switches_do_not_supply_servings(self):
        self.turn("明晚有什么饭")
        detail = self.turn(TITLE + "多少钱")
        self.assertEqual(detail["kind"], "offers")
        self.assertIn("14.00", detail["text"])
        self.assertNotIn("draft", self.turn("1"))
        self.turn("明晚有什么饭")
        self.turn("我的订单")
        self.assertNotIn("candidateIds", self.memory)
        self.assertNotIn("draft", self.turn("我要" + TITLE))
        self.assertNotIn("draft", self.turn("1"))
        self.turn("明晚有什么饭")
        self.turn("我要" + TITLE)
        self.turn("我的订单")
        self.assertNotIn("draft", self.turn("1"))
        self.ctx.create_draft.assert_not_called()

    def test_menu_position_remains_read_only_after_a_single_card_detail(self):
        self.turn("明晚有什么饭")
        for text in ("第二个多少钱", "那第二个呢"):
            detail = self.turn(text)
            self.assertEqual([row["offerId"] for row in detail["offers"]], ["m2"])
        self.ctx.create_draft.assert_not_called()

    def test_rejecting_the_selected_title_clears_the_pending_choice(self):
        for phrase in ("我不吃", "我不要", "我不选"):
            with self.subTest(phrase=phrase):
                self.memory = {}
                self.turn("明晚有什么饭")
                self.turn("我要" + TITLE)
                self.assertEqual(self.turn(phrase + TITLE)["kind"], "text")
                self.assertNotIn("offerId", self.memory)
                self.assertNotIn("draft", self.turn("两份"))
        self.ctx.create_draft.assert_not_called()

    def test_recheck_name_when_the_resident_repeats_the_date_with_the_count(self):
        self.turn("明晚有什么饭")
        self.turn("我要" + TITLE)
        self.ctx.menu[0]["title"] = "南瓜粥"
        self.assertNotIn("draft", self.turn("明天晚餐两份"))
        self.ctx.create_draft.assert_not_called()

    def test_different_days_disambiguated_by_title_and_date_or_position(self):
        self.ctx.menu[1].update(title=TITLE, serviceDate="2026-12-26")
        self.turn("查看全部菜单")
        before = self.memory
        ask = self.turn("我要后天的" + TITLE)
        self.assertIn("几份", ask["text"])
        self.assertEqual(self.turn("1")["draft"]["offerId"], "m2")
        self.memory = before
        self.assertEqual(len(self.turn("我选" + TITLE)["offers"]), 2)
        self.ctx.menu[0]["title"] = "新菜"
        self.assertNotIn("draft", self.turn("第一个"))
        self.assertNotIn("draft", self.turn("1"))
        self.ctx.create_draft.assert_called_once_with("m2", "dinner", 1)

    def test_vanished_duplicate_never_causes_a_silent_choice(self):
        self.ctx.menu[1]["title"] = TITLE
        self.turn("帮我订明晚两份")
        self.ctx.menu.pop()
        self.assertNotIn("draft", self.turn(TITLE))
        self.assertNotIn("draft", self.turn("1"))
        self.ctx.create_draft.assert_not_called()

    def test_casual_request_must_match_a_visible_title_not_a_question_or_dislike(self):
        self.turn("明晚有什么饭")
        before = self.memory
        with patch.object(self.planner, "plan", return_value=Plan(intent="decline")):
            for text in ("我想吃" + TITLE, "来碗" + TITLE):
                with self.subTest(text=text):
                    self.memory = before
                    self.ctx.create_draft.reset_mock()
                    self.assertIn("几份", self.turn(text)["text"])
                    self.ctx.create_draft.assert_not_called()
                    self.assertEqual(self.turn("1")["draft"]["totalFen"], 1400)
                    self.ctx.create_draft.assert_called_once_with("m1", "dinner", 1)
            self.ctx.create_draft.reset_mock()
            for text in ("我不想吃" + TITLE, "我想吃" + TITLE + "吗", "来碗鸡蛋面", "我想吃别的面"):
                with self.subTest(text=text):
                    self.memory = before
                    self.assertNotIn("draft", self.turn(text))
                    self.assertNotIn("bookingPrompt", self.memory)
                    self.assertNotIn("draft", self.turn("1"))
            self.ctx.create_draft.assert_not_called()

    def test_menu_selection_survives_the_turn_endpoint_and_is_scoped_to_one_conversation(self):
        with TemporaryDirectory() as directory:
            menu, ask, other, quote = play("meal_ordering", [
                {"text": "今晚有什么饭"}, {"text": "我想吃番茄牛腩饭"},
                {"text": "1", "conversation": "another"}, {"text": "1"},
            ], directory)
        self.assertEqual([t["status"] for t in (menu, ask, other, quote)], [200] * 4)
        self.assertIn("几份", ask["body"]["text"])
        self.assertEqual(ask["tools"], ["offers"])
        self.assertNotIn("draft", other["body"])
        self.assertEqual(quote["tools"], ["offers", "create_draft"])
        self.assertEqual(quote["body"]["draft"]["offerId"], menu["body"]["offers"][0]["offerId"])
        self.assertEqual(quote["body"]["draft"]["qty"], 1)
