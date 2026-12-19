"""Comparisons are read-only and based only on the resident's freshly revalidated choices."""
from unittest import TestCase
from unittest.mock import Mock

from agentflow import build_flow
from test_flow import Tools


class CompareTest(TestCase):
    def setUp(self):
        self.flow, self.ctx, self.memory = build_flow(), Tools(), {}
        self.ctx.meal_popularity = Mock(return_value=[
            {"rank": 1, "title": "番茄牛腩饭"}, {"rank": 2, "title": "青菜饭"}])
        self.ctx.visible_posts = Mock(return_value=[])
        self.ctx.offers = Mock(wraps=self.ctx.offers)

    def ask(self, text):
        turn = self.flow.invoke({"text": text, "memory": self.memory, "context": self.ctx})
        self.memory = turn["memory"]
        self.assertNotIn("draft", turn["reply"])
        self.assertNotIn("booking", self.memory)
        return turn["reply"]

    def compare(self, text, ids, *fragments):
        self.ctx.offers.reset_mock()
        reply = self.ask(text)
        self.assertEqual(reply["kind"], "offers", text)
        self.ctx.offers.assert_called_once()
        self.assertEqual([x["offerId"] for x in reply["offers"]], ids, text)
        for fragment in fragments:
            self.assertIn(fragment, reply["text"])

    def test_pair_is_by_original_display_order_and_uses_new_prices(self):
        self.ctx.menu.append(dict(self.ctx.menu[0], offerId="m3", title="粥", unitPriceFen=300))
        self.ask("今晚有什么饭")
        self.ctx.menu.reverse()
        self.ctx.menu[1]["unitPriceFen"] = 1300
        self.compare("第一和第二个哪个便宜？", ["m1", "m2"], "青菜饭", "5.00")
        self.compare("各来一份多少钱", ["m1", "m2"], "31.00")
        self.compare("那各两份呢", ["m1", "m2"], "62.00")
        self.compare("便宜的那份还有几份", ["m2"], "3 份")
        self.ctx.offers.assert_called_with(day="2026-12-02", slot="dinner")

    def test_correct_misunderstood_position_then_compare_another_item(self):
        self.ask("今天有什么饭")
        self.ask("第一个多少钱")
        self.compare("不是，我问的是第二个", ["m2"], "14.00")
        self.compare("和第一个比呢", ["m2", "m1"], "4.00")
        self.compare("这两个价格差多少", ["m2", "m1"], "4.00")
        self.compare("那贵的那个还有几份", ["m1"], "7 份")

    def test_same_price_and_disappearing_offers(self):
        self.ctx.menu[0]["unitPriceFen"] = 1400
        self.ask("今天有什么饭")
        self.compare("最便宜的是哪个", ["m1", "m2"], "14.00")
        self.compare("哪道菜剩得最多", ["m1"], "7 份")
        self.ctx.menu[0]["offerId"] = "replacement"
        self.compare("前两个各要一份多少钱", [], "重新")
        self.assertFalse(self.memory.get("candidateIds"))

    def test_cheapest_followed_by_stock_uses_just_one_card(self):
        self.ask("今晚有什么饭")
        self.compare("最便宜的是哪个", ["m2"], "14.00")
        self.compare("它还有几份", ["m2"], "3 份")
        self.compare("那另外一个呢", ["m1"], "7 份")

    def test_price_for_cheaper_dish_and_explicit_subset(self):
        self.ctx.menu.append(dict(self.ctx.menu[0], offerId="m3", title="卷饼", unitPriceFen=800))
        self.ask("今天有什么饭")
        self.compare("第一个和第三个哪个便宜", ["m1", "m3"], "10.00")
        self.compare("第二个多少钱", ["m3"], "8.00")
        self.compare("便宜的那个两份多少钱", ["m3"], "16.00")
        self.compare("贵的呢", ["m1"], "36.00")

    def test_declining_the_page_and_changing_day_is_read_only(self):
        self.ctx.menu.append(dict(self.ctx.menu[0], offerId="later", serviceDate="2026-12-03"))
        self.ask("今晚有什么饭")
        self.compare("都不想吃，明天呢", ["later"])
        self.ctx.offers.assert_called_with(day="2026-12-03", slot="dinner")

    def test_inventory_and_budget_are_rechecked_before_aggregating(self):
        self.ask("今晚20元以内有什么菜")
        self.ctx.menu[1]["remainingQty"] = 1
        self.compare("前两个各两份多少钱", ["m1", "m2"], "64.00", "余量不足")
        self.ctx.menu[1]["unitPriceFen"] = 2200
        self.compare("前两个多少钱", [], "重新")

    def test_underdetermined_references_are_not_first_two(self):
        self.ctx.menu.append(dict(self.ctx.menu[0], offerId="m3", title="粥"))
        self.ask("今天有什么饭")
        self.assertEqual(self.ask("这两个相差多少钱")["kind"], "clarify")
        self.compare("前两个都要两份多少钱", ["m1", "m2"], "64.00")
        self.ask("我的订单")
        self.ctx.offers.reset_mock()
        self.ask("哪个更便宜")
        self.ctx.offers.assert_not_called()

    def test_price_or_stock_for_ranked_dishes_requires_live_menu(self):
        self.ask("昨天销量榜")
        self.compare("前两名今天分别多少钱", ["m1", "m2"], "18.00", "14.00")
        self.ctx.offers.assert_called_with(day="2026-12-02", slot=None)
        self.compare("这两个哪个更便宜", ["m1", "m2"], "青菜饭", "4.00")
        self.ask("昨天销量榜")
        self.ctx.menu[0]["remainingQty"] = 0
        self.compare("第一名和第二名今天都有吗", ["m2"], "番茄牛腩饭", "未找到", "青菜饭")

    def test_multiple_ranked_offers_with_same_name_cannot_be_added_up(self):
        self.ask("昨天什么吃的卖的比较好")
        self.ctx.menu.append(dict(self.ctx.menu[1], offerId="other", unitPriceFen=1299))
        reply = self.ask("今天前两名各一份多少钱")
        self.assertEqual(reply["kind"], "clarify")
        self.assertNotIn("合计", reply["text"])

    def test_clarifying_service_date_completes_inventory_question_instead_of_reranking(self):
        self.ask("昨天销量榜")
        self.assertEqual(self.ask("第一名和第二名还有几份")["kind"], "clarify")
        self.compare("那今天呢", ["m1", "m2"], "7 份", "3 份")
        self.ctx.offers.assert_called_once_with(day="2026-12-02", slot=None)
        self.ctx.meal_popularity.assert_called_once()
        self.assertNotIn("pendingGroup", self.memory["rankedMenu"])

    def test_non_menu_subjects_never_reuse_the_price_selection(self):
        for text in ("二手车和自行车哪个便宜", "第一名和第二名是谁订的", "我不想买，怎么取消订单"):
            self.ask("今天有什么饭")
            self.ctx.offers.reset_mock()
            self.ask(text)
            self.ctx.offers.assert_not_called()

    def test_new_named_booking_with_explicit_day_resets_only_old_menu_ids(self):
        self.ctx.menu.append(dict(self.ctx.menu[0], offerId="later", slots=["lunch"], serviceDate="2026-12-03"))
        self.ask("今晚有什么饭")
        self.ask("前两个各来两份多少钱")
        for text in ("帮我订明天午餐一份第一个", "帮我订明天午餐一份番茄牛腩饭手机壳"):
            result = self.flow.invoke({"text": text, "memory": self.memory, "context": self.ctx})
            self.assertNotIn("draft", result["reply"])
        self.ctx.menu[0]["offerId"] = "replacement"
        same_day = self.flow.invoke({"text": "帮我订今天晚餐一份番茄牛腩饭", "memory": self.memory, "context": self.ctx})
        self.assertNotIn("draft", same_day["reply"])
        quote = self.flow.invoke({"text": "帮我订明天午餐一份番茄牛腩饭", "memory": self.memory, "context": self.ctx})
        self.assertEqual(quote["reply"]["draft"]["offerId"], "later")
        self.assertEqual([x for x in self.ctx.calls if isinstance(x, tuple)], [("draft", "later", "lunch", 1)])
