"""Read-only browsing and service dates at the resident turn boundary."""
import tempfile
import unittest
from datetime import date

from agentflow import build_flow
from meal_skill import service_date
from test_dialogue import play
from test_flow import Tools


class MealGuardsTest(unittest.TestCase):
    def test_first_turn_uses_current_dish_and_explicit_slot_and_count(self):
        flow = build_flow()
        for question in ("我要晚餐一份番茄牛腩饭", "我要番茄牛腩饭，晚餐一份"):
            ctx = Tools()
            answer = flow.invoke({"text": question, "memory": {}, "context": ctx})["reply"]
            self.assertEqual(answer["kind"], "draft")
            self.assertEqual(ctx.calls, ["offers", ("draft", "m1", "dinner", 1)])
        for question in ("我要晚餐一份番茄牛腩饭多少钱？", "我要晚餐一份番茄牛腩饭行不行",
                         "我要晚餐一份番茄牛腩饭手机壳", "我要查晚餐一份番茄牛腩饭的订单",
                         "我要晚餐一份番茄牛腩饭两份青菜饭", "我要晚餐一份番茄牛腩饭但还没决定"):
            ctx = Tools()
            answer = flow.invoke({"text": question, "memory": {}, "context": ctx})["reply"]
            self.assertNotIn("draft", answer, question)
            self.assertFalse(any(isinstance(c, tuple) for c in ctx.calls), question)

    def test_declined_quantity_is_not_a_new_booking(self):
        for veto in ("撤了吧，不订那两份了", "那两份不要了", "这次先不订了", "取消草稿", "我先不下单了"):
            with self.subTest(veto=veto), tempfile.TemporaryDirectory() as directory:
                _, stopped, later = play("meal_ordering", [
                    {"text": "今晚想订番茄牛腩饭"}, {"text": veto}, {"text": "两份"},
                ], directory)
                self.assertEqual(stopped["body"]["kind"], "text")
                self.assertEqual(stopped["tools"], [])
                self.assertNotIn("dismissedDraftId", stopped["body"])
                self.assertNotIn("create_draft", later["tools"])

    def test_count_correction_keeps_the_selected_dish(self):
        flow, ctx = build_flow(), Tools()
        first = flow.invoke({"text": "今晚想订番茄牛腩饭", "memory": {}, "context": ctx})
        second = flow.invoke({"text": "不订两份，改成一份", "memory": first["memory"], "context": ctx})
        draft = second["reply"]["draft"]
        self.assertEqual((draft["qty"], draft["slot"], draft["offerId"]), (1, "dinner", "m1"))

    def test_dismiss_last_quote_only_on_an_explicit_stop(self):
        with tempfile.TemporaryDirectory() as directory:
            card, policy, stop, later = play("meal_ordering", [
                {"text": "今晚帮我订两份番茄牛腩饭"}, {"text": "怎么取消订单？"},
                {"text": "撤了吧，不订那两份了"}, {"text": "两份"},
            ], directory)
            self.assertNotIn("dismissedDraftId", policy["body"])
            self.assertEqual(stop["body"]["dismissedDraftId"], card["body"]["draft"]["draftId"])
            self.assertIn("已提交的订单不受影响", stop["body"]["text"])
            self.assertEqual(stop["tools"], [])
            self.assertNotIn("create_draft", later["tools"])

    def test_stop_card_and_continue_reading_in_one_message(self):
        for text, kind, calls in (
                ("不订了，查我的订单", "orders", ["my_orders"]),
                ("我先不下单了，看看今天有什么饭", "offers", ["offers"]),
                ("放弃草稿，查一下我今天的订单", "orders", ["my_orders"])):
            with self.subTest(text=text), tempfile.TemporaryDirectory() as directory:
                quote, followup, after = play("meal_ordering", [
                    {"text": "帮我订两份晚餐番茄牛腩饭"}, {"text": text}, {"text": "确认下单"},
                ], directory)
                card = quote["body"]["draft"]["draftId"]
                self.assertEqual(followup["body"]["kind"], kind)
                self.assertEqual(followup["body"].get("dismissedDraftId"), card)
                self.assertEqual(followup["tools"], calls)
                self.assertNotIn("请在小程序确认卡", after["body"]["text"])
                self.assertNotIn("create_draft", after["tools"])

    def test_read_only_interruption_does_not_dismiss_a_quote(self):
        with tempfile.TemporaryDirectory() as directory:
            _, query, after = play("meal_ordering", [
                {"text": "帮我订两份晚餐番茄牛腩饭"}, {"text": "查我的订单"}, {"text": "确认下单"},
            ], directory)
            self.assertEqual(query["body"]["kind"], "orders")
            self.assertNotIn("dismissedDraftId", query["body"])
            self.assertIn("确认卡", after["body"]["text"])

    def test_browse_only_cannot_create_or_resume_draft(self):
        cases = [
            ("今晚先别帮我订两份番茄牛腩饭，我只想看看。", "offers"),
            ("不要替我预订今晚的番茄牛腩饭两份", "text"),
            ("先看看两份", "offers"),
            ("两份，我只想看看。", "offers"),
            ("今晚订两份番茄牛腩饭？我就看看", "offers"),
            ("不用你帮我订两份番茄牛腩饭", "text"),
        ]
        for text, kind in cases:
            with self.subTest(text=text), tempfile.TemporaryDirectory() as directory:
                _, browse, later = play("meal_ordering", [
                    {"text": "帮我订番茄牛腩饭"}, {"text": text}, {"text": "两份"},
                ], directory)
                self.assertEqual(browse["status"], 200)
                self.assertEqual(browse["body"]["kind"], kind)
                self.assertEqual(browse["tools"], ["offers"] if kind == "offers" else [])
                self.assertNotIn("draft", later["body"])
                self.assertNotIn("create_draft", later["tools"])

    def test_negative_first_turn_and_positive_control(self):
        with tempfile.TemporaryDirectory() as directory:
            browse, order = play("meal_ordering", [
                {"text": "今晚先别帮我订两份番茄牛腩饭，我只想看看。", "conversation": "browse"},
                {"text": "今晚帮我订两份番茄牛腩饭", "conversation": "order"},
            ], directory)
        self.assertEqual(browse["tools"], ["offers"])
        self.assertEqual(browse["body"]["kind"], "offers")
        self.assertEqual(order["tools"], ["offers", "create_draft"])
        self.assertEqual(order["body"]["draft"]["qty"], 2)

    def test_filtered_condition_cannot_turn_a_veto_into_a_booking(self):
        guarded = ("外面下雨就先别帮我订，晚餐两份", "电影票抢不到就别帮我订，晚餐两份")
        for text in guarded:
            with self.subTest(text=text), tempfile.TemporaryDirectory() as directory:
                _, second = play("meal_ordering", [
                    {"text": "帮我订番茄牛腩饭"}, {"text": text},
                ], directory)
                self.assertEqual(second["status"], 200)
                self.assertEqual(second["body"]["kind"], "text")
                self.assertEqual(second["tools"], [])
                self.assertNotIn("draft", second["body"])

    def test_stop_booking_and_answer_independent_read_request(self):
        cases = [
            ("先不订餐，只想看看我的订单", "orders", ["my_orders"]),
            ("别帮我订两份番茄牛腩饭，想问订单怎么取消", "sources", ["search_rules", "search_rules"]),
        ]
        for text, kind, calls in cases:
            with self.subTest(text=text), tempfile.TemporaryDirectory() as directory:
                _, result, after = play("meal_ordering", [
                    {"text": "帮我订番茄牛腩饭"}, {"text": text}, {"text": "晚餐两份"},
                ], directory)
                self.assertEqual(result["body"]["kind"], kind)
                self.assertEqual(result["tools"], calls)
                if kind == "sources":
                    self.assertEqual(result["body"]["citations"][0]["docId"], "cancel")
                self.assertNotIn("create_draft", after["tools"])

    def test_negating_a_different_booking_keeps_the_explicit_meal_request(self):
        for clause in ("机票先别帮我订", "先别帮我订电影票", "下雨就别帮我订票了", "别帮我订两张电影票"):
            with self.subTest(clause=clause), tempfile.TemporaryDirectory() as directory:
                meal = play("meal_ordering", [
                    {"text": clause + "，晚饭帮我订两份番茄牛腩饭"},
                ], directory)[0]
                self.assertEqual(meal["body"]["kind"], "draft")
                self.assertEqual(meal["tools"], ["offers", "create_draft"])
                self.assertEqual(meal["body"]["draft"]["qty"], 2)

    def test_browsing_again_does_not_cancel_an_existing_quote(self):
        for browse_text, kind in (("我只想看看菜单", "offers"), ("我就看看", "text")):
            with self.subTest(text=browse_text), tempfile.TemporaryDirectory() as directory:
                original, browse, confirmation = play("meal_ordering", [
                    {"text": "帮我订两份晚餐番茄牛腩饭"},
                    {"text": browse_text}, {"text": "确认下单"},
                ], directory)
                self.assertEqual(original["body"]["kind"], "draft")
                self.assertEqual(browse["body"]["kind"], kind)
                self.assertNotIn("create_draft", browse["tools"])
                self.assertNotIn("event", browse["body"])
                self.assertIn("确认卡", confirmation["body"]["text"])
                self.assertEqual(confirmation["tools"], [])

    def test_select_a_displayed_meal_by_name_at_the_turn_endpoint(self):
        for selection in ("番茄牛腩饭，晚餐两份", "番茄牛腩饭，晚餐，2份。", "晚餐两份番茄牛腩饭"):
            with self.subTest(selection=selection), tempfile.TemporaryDirectory() as directory:
                menu, order = play("meal_ordering", [
                    {"text": "今晚有什么饭"}, {"text": selection},
                ], directory)
                self.assertEqual(menu["body"]["kind"], "offers")
                self.assertEqual(order["tools"], ["offers", "create_draft"])
                quoted = order["body"]["draft"]
                self.assertEqual((quoted["qty"], quoted["slot"], quoted["totalFen"]), (2, "dinner", 3600))

    def test_menu_reply_revalidates_displayed_ids_and_literal_title_without_model(self):
        import httpx
        from planner import FunctionPlanner

        def unexpected_request(request):
            self.fail("A clear menu choice should not need the model")
        graph = build_flow(FunctionPlanner("xai", "test", "test", transport=httpx.MockTransport(unexpected_request)))
        for title, live_id, live_title, expected in (
            ("鲜虾云吞", "m1", "鲜虾云吞", "draft"),
            ("番茄牛腩面", "m1", "番茄牛腩饭", "clarify"),
            ("番茄牛腩饭", "replacement", "番茄牛腩饭", "clarify"),
            ("一部手机", "m1", "番茄牛腩饭", "clarify"),
        ):
            with self.subTest(title=title, live_id=live_id):
                tools = Tools()
                tools.menu = [{**tools.menu[0], "offerId": live_id, "title": live_title}]
                state = graph.invoke({"text": f"{title}，晚餐两份", "context": tools,
                                      "memory": {"candidateIds": ["m1"]}})
                self.assertEqual(state["reply"]["kind"], expected)
                self.assertEqual(tools.calls, ["offers", ("draft", "m1", "dinner", 2)]
                                 if expected == "draft" else ["offers"])

    def test_named_menu_reply_requires_selection_and_prior_menu(self):
        for text, has_menu in (
            ("番茄牛腩饭，晚餐两份多少钱？", True),
            ("番茄牛腩饭，晚餐两份，价格多少", True),
            ("不要番茄牛腩饭，晚餐两份", True),
            ("不要来两份番茄牛腩饭晚餐", True),
            ("晚餐来两份番茄牛腩饭但我还没决定", True),
            ("我选番茄牛腩饭晚餐两份三份", True),
            ("我要订番茄牛腩面，晚餐两份", True),
            ("我要订番茄牛腩饭手机壳，晚餐两份", False),
            ("番茄牛腩饭，晚餐两份，我只想看看", True),
            ("番茄牛腩饭，晚餐两份", False),
        ):
            with self.subTest(text=text, has_menu=has_menu), tempfile.TemporaryDirectory() as directory:
                history = [{"text": "今晚有什么饭"}] if has_menu else []
                result = play("meal_ordering", history + [{"text": text}], directory)[-1]
                self.assertNotIn("create_draft", result["tools"])
                self.assertNotIn("draft", result["body"])
                if "多少钱" in text or "价格" in text:
                    self.assertEqual(result["body"]["kind"], "offers")

    def test_total_price_for_explicit_quantity_remains_read_only(self):
        for text, expect_total in (
            ("番茄牛腩饭，晚餐，2份多少钱？", True),
            ("帮我订晚餐番茄牛腩饭两份要多少钱？", True),
            ("晚餐两份番茄牛腩饭的单价是多少？", False),
        ):
            with self.subTest(text=text), tempfile.TemporaryDirectory() as directory:
                _, price = play("meal_ordering", [{"text": "今晚有什么饭"}, {"text": text}], directory)
                self.assertEqual(price["tools"], ["offers"])
                self.assertIn("单价 18.00 元", price["body"]["text"])
                self.assertEqual("2 份合计 36.00 元" in price["body"]["text"], expect_total)

    def test_day_after_tomorrow_isolated_from_todays_menu(self):
        tools = Tools()
        tools.today = lambda: date(2026, 12, 30)
        today_offer = {**tools.menu[0], "serviceDate": "2026-12-30"}
        later_offer = {**tools.menu[1], "serviceDate": "2027-01-01"}
        graph = build_flow()
        def ask(text, memory):
            return graph.invoke({"text": text, "context": tools, "memory": memory})
        tools.menu = [today_offer]
        empty = ask("后天有什么饭", {})["reply"]
        self.assertEqual(empty["kind"], "offers")
        self.assertEqual(empty["offers"], [])
        self.assertIn("2027-01-01", empty["text"])

        tools.menu.append(later_offer)
        menu = ask("今天有什么饭", {})
        self.assertEqual(menu["reply"]["offers"], [today_offer])
        future = ask("那后天呢？", menu["memory"])["reply"]
        self.assertEqual(future["kind"], "offers")
        self.assertEqual(future["offers"], [later_offer])
        self.assertEqual(service_date("大后天晚上", tools), "2027-01-02")
        ambiguous = ask("明天或后天有什么饭", {})["reply"]
        self.assertEqual(ambiguous["kind"], "clarify")

    def test_past_and_fixed_dates_use_same_calendar(self):
        tools = Tools()
        tools.today = lambda: date(2024, 3, 1)
        self.assertEqual(service_date("昨天的午餐", tools), "2024-02-29")
        self.assertEqual(service_date("2024-03-03（后天）", tools), "2024-03-03")
        self.assertEqual(service_date("2024-02-30", tools), "invalid")
