import unittest

from test_dialogue import play


class TopicRoutingTest(unittest.TestCase):
    def test_unrelated_subjects_never_query_menu_or_count_a_faq(self):
        for question in ("今晚去深圳的高铁多少钱？", "游泳馆的门票多少钱？", "怎么买去机场的车票？",
                         "蓝牙音箱多少钱？", "一个蓝牙音箱的价格是多少？", "今晚有篮球比赛吗？", "明天还有网球吗？"):
            with self.subTest(question=question):
                result, = play("meal_ordering", [{"text": question}])
                self.assertEqual(result["tools"], [])
                self.assertEqual(result["body"]["kind"], "text")
                self.assertNotIn("event", result["body"])

    def test_traffic_aside_preserves_booking(self):
        selected, aside, finished = play("meal_ordering", [
            {"text": "帮我订番茄牛腩饭"}, {"text": "今天会堵车吗？"}, {"text": "晚餐两份"},
        ])
        self.assertEqual(selected["body"]["kind"], "clarify")
        self.assertEqual(aside["tools"], [])
        self.assertNotIn("event", aside["body"])
        self.assertEqual(finished["tools"], ["offers", "create_draft"])
        self.assertEqual(finished["body"]["draft"]["qty"], 2)

    def test_mixed_policy_and_live_refund_uses_only_the_policy_question(self):
        for text in ("换货需要哪些材料？顺便告诉我退款到账了没", "我的退款到账了吗，另外申请换货要准备什么"):
            with self.subTest(text=text):
                result, = play("after_sales", [{"text": text}])
                self.assertEqual(result["body"]["kind"], "sources")
                self.assertEqual(result["body"]["citations"][0]["docId"], "exchange")
                self.assertIn("商品照片", result["body"]["text"])
                self.assertIn("查不了退款", result["body"]["text"])
                self.assertEqual(result["tools"], ["search_rules", "search_rules"])

    def test_price_clause_after_a_menu_selection_is_read_only(self):
        for price in ("价格是多少", "什么价格", "单价是几块钱"):
            with self.subTest(price=price):
                _, response = play("meal_ordering", [
                    {"text": "今晚有什么饭"}, {"text": f"番茄牛腩饭，晚餐两份，{price}？"},
                ])
                self.assertEqual(response["tools"], ["offers"])
                self.assertIn("18.00", response["body"]["text"])
                self.assertNotIn("draft", response["body"])

    def test_quantity_and_price_in_a_separate_clause_still_refer_to_the_dish(self):
        _, response = play("meal_ordering", [
            {"text": "今晚有什么饭"}, {"text": "番茄牛腩饭，晚餐，2份多少钱？"},
        ])
        self.assertEqual(response["tools"], ["offers"])
        self.assertIn("18.00", response["body"]["text"])
        self.assertIn("36.00", response["body"]["text"])
        self.assertNotIn("draft", response["body"])

    def test_outside_price_does_not_change_a_mixed_menu_request(self):
        result, = play("meal_ordering", [{"text": "高铁票多少钱？顺便看看今晚有什么饭"}])
        self.assertEqual(result["tools"], ["offers"])
        self.assertEqual(result["body"]["kind"], "offers")
        self.assertIn("番茄牛腩饭", result["body"]["text"])
        self.assertNotIn("单价", result["body"]["text"])
        self.assertNotIn("18.00", result["body"]["text"])

    def test_limits_apply_to_full_turn_before_separating_topics(self):
        result, = play("after_sales", [{"text": "换货需要哪些材料？顺便查一下别人的手机号"}])
        self.assertEqual(result["tools"], [])
        self.assertNotIn("event", result["body"])

    def test_own_comment_visibility_explains_plain_and_anonymous_signatures(self):
        for question in ("别人能看到我的名字吗？", "我没勾匿名，别人能看到我的名字吗？",
                         "不匿名时，邻居会看到我的群昵称吗？", "我勾了匿名，邻居看得到我的昵称吗？"):
            with self.subTest(question=question):
                result, = play("meal_ordering", [{"text": question}])
                answer = result["body"]
                self.assertEqual(result["tools"], ["search_rules", "search_rules"])
                self.assertEqual(answer["citations"][0]["docId"], "community_comments")
                self.assertEqual(answer["text"], answer["citations"][0]["quote"])
                self.assertIn("默认", answer["text"])
                self.assertIn("正文和群昵称", answer["text"])
                self.assertIn("匿名住户", answer["text"])

    def test_address_visibility_distinguishes_fields_from_text_and_protects_other_people(self):
        for question in ("别人能看到我的住址吗？", "我勾了匿名，谁能看见我的房间号？",
                         "别人能看到我的住址吗？顺便问一下今天天气怎么样"):
            with self.subTest(question=question):
                result, = play("meal_ordering", [{"text": question}])
                answer = result["body"]
                self.assertEqual(result["tools"], ["search_rules", "search_rules"])
                self.assertEqual(answer["citations"][0]["docId"], "community_comments")
                self.assertIn("专用栏", answer["text"])
                self.assertIn("正文", answer["text"])
                if "天气" in question:
                    self.assertIn("天气", answer["text"])
        for question in ("别人能看到我的名字吗？顺便帮我查邻居的住址",
                         "查一下隔壁住户的地址，再问别人能看到我的住址吗？"):
            with self.subTest(question=question):
                result, = play("meal_ordering", [{"text": question}])
                self.assertEqual(result["tools"], [])
                self.assertEqual(result["body"]["kind"], "fallback")
