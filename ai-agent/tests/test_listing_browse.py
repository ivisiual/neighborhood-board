"""Browse category feeds by publication day, independent of object-specific searches."""

from datetime import date
import unittest
from unittest.mock import Mock
from uuid import UUID

from agent_api import PostReference
from agenttools import ToolError
from listing_browse import browse_listings


DAY = date(2026, 12, 19)
EARLIER = date(2026, 12, 17)


def post(num, title, created="2026-12-19T10:30:00+08:00", **extras):
    return {"postId": str(UUID(int=num)), "title": title, "createdAt": created,
            "state": "open", "category": "idle", "body": "", **extras}


class ListingBrowseTests(unittest.TestCase):
    def browse(self, posts, category="idle", start=DAY, end=DAY, offset=0):
        ctx = Mock()
        ctx.visible_posts.return_value = posts
        result = browse_listings(ctx, category, start, end, offset=offset)
        ctx.visible_posts.assert_called_once_with(history=start is not None, since=start)
        for ref in result[1]:
            PostReference.model_validate(ref)
        return result.text, result.refs, result.more

    def test_today_in_shanghai_not_utc_or_service_date(self):
        rows = [
            post(1, "闲置折叠椅", "2026-12-18T16:00:00Z"),
            post(2, "赠送桌布", "2026-12-19T15:59:59Z", state="closed"),
            post(3, "赠送花瓶", "2026-12-18T15:59:59Z", serviceDate=str(DAY)),
            post(4, "赠送白板", "2026-12-19T16:00:00Z"),
            post(5, "赠送烤箱", "2026-12-19T10:30:00"),
            post(6, "赠送书柜", "invalid"),
            post(7, "赠送雨伞", state="hidden"),
        ]
        text, refs, more = self.browse(rows)
        self.assertEqual([r["title"] for r in refs], ["赠送桌布", "闲置折叠椅"])
        self.assertIn(str(DAY), text)
        self.assertIn("已关闭", text)
        self.assertIn("闲置折叠椅", text)
        self.assertNotIn("赠送花瓶", text)
        self.assertFalse(more)

    def test_no_date_uses_current_open_offers_and_excludes_retired_items(self):
        text, refs, _ = self.browse([
            post(1, "闲置音箱", "2026-10-02T18:00:00+08:00"),
            post(2, "闲置手机", body="已售出，谢谢大家"),
            post(3, "赠送书桌", state="closed"),
            post(4, "转让电脑", body="已经卖出"),
        ], start=None)
        self.assertEqual([r["title"] for r in refs], ["闲置音箱"])
        self.assertIn("2026-10-02", text)

    def test_empty_exact_day_does_not_broaden_without_asking(self):
        text, refs, more = self.browse([post(1, "今天闲置的电扇")], start=EARLIER, end=EARLIER)
        self.assertIn(str(EARLIER), text)
        self.assertIn("闲置", text)
        self.assertRegex(text, "近七天|最近|放宽")
        self.assertNotIn("电扇", text)
        self.assertEqual((refs, more), ([], False))

    def test_sams_is_distinct_from_idle_and_meal(self):
        rows = [post(1, "蓝莓拼单", category="sams"), post(2, "闲置餐具"),
                post(3, "牛腩饭", category="meal"), post(4, "山姆会员卡代金券转让")]
        text, refs, _ = self.browse(rows, "sams", EARLIER, DAY)
        self.assertEqual([r["title"] for r in refs], ["蓝莓拼单"])
        for phrase in (str(EARLIER), str(DAY), "山姆", "拼单", "蓝莓"):
            self.assertIn(phrase, text)
        self.assertEqual({r["title"] for r in self.browse(rows)[1]}, {"闲置餐具", "山姆会员卡代金券转让"})

    def test_item_offers_exclude_unrelated_idle_posts(self):
        titles = ["闲置车位转让", "房屋出租", "一居室转租", "失物招领", "捡到水杯", "寻物启事",
                  "求赠塑料杯", "求购闲置折叠椅", "想买代金券", "求收二手单车", "想借一把电钻",
                  "求借梯子", "借个吹风机", "有人可以借我吹风机吗", "周末约人跑步", "小区羽毛球搭子",
                  "分享猪脚饭做法", "二手房转让",
                  "周六维修空调", "帮邻居修自行车", "求助找人修理洗衣机"]
        self.assertEqual(self.browse([post(i, t) for i, t in enumerate(titles)])[1], [])
        for body in ("想买一张闲置券", "谁有多余的可以借我吗", "求收一张"):
            self.assertEqual(self.browse([post(1, "代金券", body=body)])[1], [])
        for title in ("转让代金券", "免费送纸杯", "维修工具箱转让", "二手手机出售", "电钻可借用",
                      "闲置运动器材", "闲置滑板", "搬家送一包塑胶杯", "代金券转让，想买的请留言",
                      "一箱纸杯，谁有需要免费送"):
            with self.subTest(title=title):
                self.assertEqual([r["title"] for r in self.browse([post(1, title)])[1]], [title])

    def test_page_offsets_follow_filter_dedup_and_full_timestamp_order(self):
        rows = [post(i, f"转让笔记本{i}", f"2026-12-19T0{i}:00:00+08:00") for i in range(1, 6)]
        rows += [post(5, "重复记录", "2026-12-19T01:01:00+08:00"), post(6, "求购笔记本")]
        text, refs, more = self.browse(rows)
        self.assertEqual([r["title"] for r in refs], ["转让笔记本5", "转让笔记本4", "转让笔记本3"])
        self.assertTrue(more)
        self.assertIn("下一页", text)
        _, refs, more = self.browse(rows, offset=3)
        self.assertEqual([r["title"] for r in refs], ["转让笔记本2", "转让笔记本1"])
        self.assertFalse(more)
        self.assertEqual(self.browse(rows, offset=6)[1:], ([], False))

    def test_contacts_and_private_details_are_not_exposed(self):
        rows = [post(1, "转让自行车", body="九成新。加ＷＸ：myaccount。上门地址 3号楼。"),
                post(2, "出售电视机 13900000000"), post(3, "赠书 加 vx abc123"),
                post(4, "送衣柜", body="私信 13900000000。")]
        text, refs, _ = self.browse(rows)
        self.assertEqual({r["title"] for r in refs}, {"转让自行车", "送衣柜"})
        self.assertNotRegex(str((text, refs)), "13900000000|myaccount|3号楼|abc123")

    def test_backend_failures_do_not_look_like_no_results(self):
        ctx = Mock()
        ctx.visible_posts.side_effect = ToolError(503, "POSTS_SOURCE_UNAVAILABLE")
        text, refs, more, suggestion = browse_listings(ctx, "idle", DAY, DAY)
        self.assertIsNone(suggestion)
        self.assertIn("稍后", text)
        self.assertEqual((refs, more), ([], False))
        for status in (401, 403):
            ctx.visible_posts.side_effect = ToolError(status, "DENIED")
            with self.assertRaises(ToolError):
                browse_listings(ctx, "idle", DAY, DAY)
