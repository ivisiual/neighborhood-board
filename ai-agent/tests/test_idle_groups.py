"""Subcategories require an actual item matching the requested group and day."""
from datetime import date
from unittest import TestCase
from unittest.mock import Mock

from agentflow import build_flow
from test_flow import Tools


class IdleGroupsTest(TestCase):
    def setUp(self):
        self.flow = build_flow()
        self.ctx = Tools()
        self.memory = {}
        self.ctx.visible_posts = Mock(return_value=[
            {"postId": str(i), "title": title, "category": category, "state": state, "createdAt": stamp}
            for i, (title, category, state, stamp) in enumerate([
                ("闲置转让电饭煲", "idle", "open", "2026-11-29T16:00:00Z"),
                ("转让双门冰箱", "idle", "closed", "2026-11-30T15:59:59Z"),
                ("闲置转让换鞋凳", "idle", "open", "2026-11-30T06:10:11Z"),
                ("求购电饭煲", "idle", "open", "2026-11-30T06:10:11Z"),
                ("转让空调遥控器", "idle", "open", "2026-11-30T06:10:11Z"),
                ("转让微波炉", "idle", "open", "2026-11-30T16:00:00Z"),
                ("冰箱拼单", "sams", "open", "2026-11-30T06:10:11Z"),
                ("闲置电风扇", "idle", "hidden", "2026-11-30T06:10:11Z"),
            ])
        ])

    def titles(self, question):
        state = self.flow.invoke({"text": question, "memory": self.memory, "context": self.ctx})
        self.memory = state["memory"]
        self.assertNotIn("draft", state["reply"])
        return [item["title"] for item in state["reply"].get("postReferences", [])]

    def test_group_filter_is_applied_before_pagination_and_retained_on_date_edit(self):
        self.assertEqual(self.titles("查一下前天有什么闲置家电"), ["转让双门冰箱", "闲置转让电饭煲"])
        self.ctx.visible_posts.assert_called_once_with(history=True, since=date(2026, 11, 30))
        self.assertEqual(self.titles("昨天呢"), ["转让微波炉"])
        self.assertEqual(self.titles("前天有哪些二手家具"), ["闲置转让换鞋凳"])
        self.assertEqual(self.titles("前天的拼单呢"), ["冰箱拼单"])

    def test_short_more_does_not_widen_an_empty_day_without_consent(self):
        self.assertEqual(self.titles("今天有什么闲置"), [])
        self.ctx.visible_posts.reset_mock()
        self.assertEqual(self.titles("还有吗？"), [])
        self.ctx.visible_posts.assert_not_called()
        self.assertEqual(self.memory["listing"]["suggested"], "最近七天")
        first = self.titles("好")
        self.assertEqual(len(first), 3)
        second = self.titles("还有没有")
        self.assertTrue(second)
        self.assertTrue(set(first).isdisjoint(second))
        self.ctx.visible_posts.reset_mock()
        self.assertEqual(self.titles("还有吗"), [])
        self.ctx.visible_posts.assert_not_called()
        self.assertEqual(self.memory["listing"]["category"], "idle")

    def test_group_and_specific_product_are_different(self):
        self.assertEqual(self.titles("前天有哪些闲置的小家电"), ["闲置转让电饭煲"])
        self.assertEqual(self.titles("前天有闲置电饭煲吗"), ["闲置转让电饭煲"])
        self.assertEqual(self.titles("查一下昨天有没有二手微波炉"), ["转让微波炉"])
        self.assertNotIn("listing", self.memory)
        self.assertEqual(self.titles("前天有什么二手数码产品"), [])
        self.assertEqual(self.titles("好"), [])
        self.assertIn("数码", self.memory["listing"]["group"])

    def test_time_shift_changes_publication_dates_after_empty_day_and_resets_page(self):
        self.assertEqual(self.titles("小区今天有没啥二手闲置"), [])
        self.assertEqual(self.titles("那再往前两天的呢"), ["转让双门冰箱", "转让空调遥控器", "闲置转让换鞋凳"])
        self.assertEqual(self.memory["listing"]["start"], "2026-11-30")
        self.assertEqual(self.memory["listing"]["end"], "2026-11-30")
        self.assertEqual(self.titles("下一页"), ["闲置转让电饭煲"])
        self.assertEqual(self.titles("往后一天"), ["转让微波炉"])
        self.assertEqual(self.memory["listing"]["offset"], 0)
        self.assertEqual(self.titles("改查前天的二手家电"), ["转让双门冰箱", "闲置转让电饭煲"])
        self.ctx.visible_posts.reset_mock()
        self.assertEqual(self.titles("那往后挪三天呢"), [])
        self.ctx.visible_posts.assert_not_called()
        self.assertEqual(self.titles("往后移1天的看看"), ["转让微波炉"])
        self.assertEqual(self.memory["listing"]["group"], "家电")
        self.ctx.visible_posts.assert_called_once_with(history=True, since=date(2026, 12, 1))
        self.assertEqual(self.titles("按同样条件改查前天"), ["转让双门冰箱", "闲置转让电饭煲"])
        self.assertEqual(self.titles("前天的山姆拼单呢"), ["冰箱拼单"])
        self.assertNotIn("group", self.memory["listing"])
