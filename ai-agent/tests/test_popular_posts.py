"""Visible meal-post counts are a reference only when bookings cannot establish a ranking."""

from datetime import date
import unittest
from unittest.mock import Mock
from uuid import UUID

from agent_api import PostReference
from agenttools import ToolError
from popular_posts import meal_post_examples


START = date(2026, 12, 13)
END = date(2026, 12, 19)


def post(num, title, created="2026-12-16T15:30:00+08:00", **extras):
    return {"postId": str(UUID(int=num)), "title": title, "createdAt": created, "state": "open",
            "body": "请联系 13900000000。", "category": "meal", **extras}


class MealPostExamplesTest(unittest.TestCase):
    def lookup(self, rows, slot=None):
        ctx = Mock()
        ctx.visible_posts.return_value = rows
        result = meal_post_examples(ctx, START, END, slot)
        ctx.visible_posts.assert_called_once_with(history=True, since=START)
        return result

    def test_frequency_then_recency_with_one_recent_reference_per_title(self):
        first = post(1, "番茄牛腩饭", "2026-12-12T16:00:00Z", state="closed")
        recent = post(2, "番茄牛腩饭")
        last = post(3, "时蔬饭", "2026-12-19T15:59:59Z")
        text, refs = self.lookup([
            first, last, last, recent, post(4, "青椒肉丝", "2026-12-17T01:00:00Z"),
            post(5, "排骨汤", "2026-12-17T06:00:00+08:00"),
        ])
        self.assertEqual([r["postId"] for r in refs], [recent["postId"], last["postId"], str(UUID(int=4))])
        for row in refs:
            PostReference.model_validate(row)
        self.assertIn("番茄牛腩饭", text)
        self.assertIn("2 条", text)
        self.assertIn("仅供参考", text)
        self.assertNotRegex(str((text, refs)), r"13900000000|最火|人气|销量|冠军")
        self.assertIn("并列", text)

    def test_shanghai_window_and_only_visible_meal_titles(self):
        self.assertEqual(self.lookup([
            post(1, "太早", "2026-12-12T15:59:59Z"),
            post(2, "未来", "2026-12-19T16:00:00Z"),
            post(3, "没有时区", "2026-12-17T12:00:00"),
            post(4, "无效日期", "bad"),
            post(5, "隐藏", state="hidden"),
            post(6, "闲置", category="idle"),
            post(7, "拼单", category="sams"),
            post(8, "电话 13900000000"),
            post(9, "炒饭 ＷＸ：myaccount"),
            post(10, "加 vx abc1234"),
            post(11, "3号楼饭团"),
            post(12, "  "),
        ]), ("", []))

    def test_requested_slot_requires_structured_evidence(self):
        unknown = post(1, "明晚吃粥")
        lunch = post(2, "午餐饭团", slots=["lunch"])
        both = post(3, "煲仔饭", slots=["lunch", "dinner"])
        self.assertEqual(self.lookup([unknown, lunch], "dinner"), ("", []))
        _, refs = self.lookup([unknown, lunch, both], "dinner")
        self.assertEqual([r["title"] for r in refs], ["煲仔饭"])

    def test_source_unavailable_is_distinct_from_auth_failure(self):
        ctx = Mock()
        for status in (404, 500, 503):
            ctx.visible_posts.side_effect = ToolError(status, "NO_FEED")
            self.assertEqual(meal_post_examples(ctx, START, END), ("", []))
        for status in (401, 403, 422):
            ctx.visible_posts.side_effect = ToolError(status, "DENIED")
            with self.assertRaises(ToolError) as raised:
                meal_post_examples(ctx, START, END)
            self.assertEqual(raised.exception.status, status)
