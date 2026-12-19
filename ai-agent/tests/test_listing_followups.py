"""Check actual references across date, category and item changes."""
from datetime import date
from unittest import TestCase
from unittest.mock import Mock

from agentflow import build_flow
from test_flow import Tools


class MarketFollowupsTest(TestCase):
    def setUp(self):
        self.flow = build_flow()
        self.ctx = Tools()
        self.memory = {}
        self.ctx.visible_posts = Mock(return_value=[
            {"postId": key, "title": title, "category": category, "createdAt": stamp, "state": "open"}
            for key, title, category, stamp in [
                ("chair", "实木餐椅转让", "idle", "2026-11-29T16:00:00Z"),
                ("fridge", "双门冰箱转让", "idle", "2026-11-30T14:01:02Z"),
                ("want", "求购二手冰箱", "idle", "2026-11-30T14:02:02Z"),
                ("sams", "牛奶拼单", "sams", "2026-11-30T15:59:59Z"),
                ("table", "转让折叠书桌", "idle", "2026-11-30T16:00:00Z"),
                ("oven", "转让微波炉", "idle", "2026-12-01T02:12:00Z"),
                ("part", "转让微波炉配件", "idle", "2026-12-01T03:40:00Z"),
                ("same", "微波炉拼单", "sams", "2026-12-01T06:15:01Z"),
                ("wrong", "转让微波炉", "idle", "2026-12-01T16:00:00Z"),
                ("today", "牛奶拼单", "sams", "2026-12-02T06:00:00Z"),
            ]
        ])

    def turn(self, text):
        state = self.flow.invoke({"text": text, "memory": self.memory, "context": self.ctx})
        self.memory = state["memory"]
        self.assertNotIn("draft", state["reply"])
        return state["reply"]

    def check_posts(self, text, day, *expected):
        self.ctx.visible_posts.reset_mock()
        reply = self.turn(text)
        self.ctx.visible_posts.assert_called_once_with(history=True, since=date.fromisoformat(day))
        self.assertEqual([r["postId"] for r in reply.get("postReferences", [])], list(expected), text)
        self.assertEqual(self.ctx.calls, [])

    def test_narrow_then_switch_columns_keeps_the_day_and_clears_the_old_filter(self):
        self.check_posts("前天有啥闲置", "2026-11-30", "fridge", "chair")
        self.check_posts("只看家具", "2026-11-30", "chair")
        self.check_posts("那家电呢", "2026-11-30", "fridge")
        self.check_posts("换到昨天", "2026-12-01", "oven")
        self.check_posts("看看拼单", "2026-12-01", "same")
        self.check_posts("回到闲置", "2026-12-01", "part", "oven", "table")
        self.check_posts("只看书桌", "2026-12-01", "table")
        self.check_posts("再往前一天", "2026-11-30")

    def test_change_from_category_to_specific_item_and_back(self):
        self.check_posts("昨天有什么闲置家电", "2026-12-01", "oven")
        self.check_posts("那有没有微波炉", "2026-12-01", "oven")
        self.check_posts("换成冰箱呢", "2026-12-01")
        self.check_posts("那查前天的", "2026-11-30", "fridge")
        self.check_posts("不限品类，全部看看", "2026-11-30", "fridge", "chair")
        self.check_posts("切到山姆拼单", "2026-11-30", "sams")
        self.check_posts("换回二手家具", "2026-11-30", "chair")

    def test_switches_are_not_open_ended_searches(self):
        self.check_posts("看看昨天的二手", "2026-12-01", "part", "oven", "table")
        self.check_posts("看看拼单", "2026-12-01", "same")
        self.check_posts("返回闲置区", "2026-12-01", "part", "oven", "table")
        self.check_posts("只看前天的家电", "2026-11-30", "fridge")
        self.check_posts("只找二手冰箱", "2026-11-30", "fridge")

    def test_product_dates_are_exact_even_when_the_same_title_was_posted_twice(self):
        self.check_posts("今天有闲置微波炉吗", "2026-12-02", "wrong")
        self.check_posts("昨天有闲置微波炉吗", "2026-12-01", "oven")
        self.check_posts("那改查前天呢", "2026-11-30")
        self.check_posts("昨天呢", "2026-12-01", "oven")
        self.ctx.visible_posts.reset_mock()
        self.assertEqual(self.turn("明天有闲置微波炉吗")["kind"], "clarify")
        self.ctx.visible_posts.assert_not_called()

    def test_group_aliases_and_pool_items_use_the_selected_window(self):
        self.check_posts("昨天二手市场", "2026-12-01", "part", "oven", "table")
        self.check_posts("那家具类呢", "2026-12-01", "table")
        self.check_posts("只看家电的帖子", "2026-12-01", "oven")
        self.check_posts("只看家具/家电呢", "2026-12-01", "oven", "table")
        self.check_posts("看看拼单", "2026-12-01", "same")
        self.check_posts("有牛奶吗", "2026-12-01")
        self.check_posts("查前天的", "2026-11-30", "sams")

    def test_explicit_current_request_resets_dates(self):
        self.check_posts("前天有什么闲置", "2026-11-30", "fridge", "chair")
        self.ctx.visible_posts.reset_mock()
        reply = self.turn("看看现在的拼单")
        self.ctx.visible_posts.assert_called_once_with(history=False, since=None)
        self.assertEqual([item["postId"] for item in reply["postReferences"]], ["today", "same", "sams"])

    def test_negative_questions_do_not_read_idle_or_reuse_category_data(self):
        for text in ("怎么发布二手家具", "给我卖冰箱的电话", "我的订单", "昨天吃的什么卖得最好",
                     "微波炉可以带到取餐点吗", "我想出售旧冰箱", "怎么清洁空调", "今天有什么午餐"):
            with self.subTest(text=text):
                self.ctx.calls.clear()
                self.ctx.meal_popularity = Mock(return_value=[{"rank": 1, "title": "蔬菜饭"}])
                self.check_posts("昨天有啥闲置", "2026-12-01", "part", "oven", "table")
                self.ctx.visible_posts.reset_mock()
                self.turn(text)
                self.ctx.visible_posts.assert_not_called()
                self.assertNotIn("listing", self.memory)

    def test_menu_budget_change_before_an_explicit_new_topic(self):
        self.turn("今晚20元以内的菜有哪些")
        self.ctx.calls.clear()
        self.check_posts("不看价格了，看看昨天的二手家具", "2026-12-01", "table")
        self.assertNotIn("menuFilters", self.memory)
        self.memory = {}
        self.ctx.visible_posts.reset_mock()
        reply = self.turn("不看价格了，看看二手车")
        self.ctx.visible_posts.assert_called_once()
        self.assertFalse(reply.get("citations"))
        self.assertFalse(reply.get("postReferences"))
