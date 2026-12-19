"""Keep item sales, loan offers and buyer requests separate across date refinements."""

from datetime import date
import json
from pathlib import Path
import unittest

from post_search import answer_posts, post_subject, refine_post_question


SUITE = json.loads((Path(__file__).resolve().parents[1] / "profiles/meal_ordering/eval/post_retrieval.json").read_text())
TODAY = date.fromisoformat(SUITE["today"])


def ids(question, rows=None):
    _, refs = answer_posts(question, SUITE["posts"] if rows is None else rows, today=TODAY)
    return [r["postId"] for r in refs]


class ItemSaleTests(unittest.TestCase):
    def test_buying_does_not_surface_loan_only_posts(self):
        for text in ("有人转让电钻吗", "有没有二手电钻", "想买二手电钻", "有没有人卖电钻",
                     "有邻居愿意出电钻吗", "有人在转手电钻吗", "想买一把手电钻"):
            with self.subTest(text=text):
                self.assertEqual(ids(text), ["drill-sale"])
                subject = post_subject(text)
                self.assertTrue(subject)
                self.assertEqual(ids(refine_post_question("那最近七天呢", subject)), ["drill-sale"])
        for text in ("能借到打孔用的电钻吗", "能借个二手电钻吗", "有人出借手电钻吗"):
            with self.subTest(text=text):
                self.assertEqual(ids(text), ["drill"])

    def test_sale_and_loan_qualifiers_and_buyer_direction(self):
        rows = [dict(postId=str(i), title=t, body=b, category="idle", state="open",
                     createdAt="2026-12-04T09:30:00+08:00") for i, (t, b) in enumerate([
            ("二手电钻", "只借不卖。"), ("转让旧电钻", "可借也可卖。"),
            ("求收二手电钻", "需要一把。"), ("闲置电钻", "可短借，暂不转让。"),
            ("电钻出售", "不出借。"), ("求购电钻", "可以上门收。"),
            ("电钻使用说明", "工具维护经验分享。"),
        ])]
        self.assertCountEqual(ids("有没有二手电钻", rows), ["1", "4"])
        self.assertCountEqual(ids("有人转让电钻吗", rows), ["1", "4"])
        self.assertCountEqual(ids("有没有人求购电钻", rows), ["2", "5"])
        self.assertCountEqual(ids("有没有人求收电钻", rows), ["2", "5"])
        self.assertCountEqual(ids("借把电钻", rows), ["0", "1", "3"])

    def test_not_specific_to_drills(self):
        rows = [dict(postId=str(i), title=t, body=b, category="idle", state="open",
                     createdAt="2026-12-04T09:30:00+08:00") for i, (t, b) in enumerate([
            ("折叠椅可借用", "当天归还"), ("搬家转让折叠椅", "有意请留言"),
            ("求购折叠椅", "需要两张"), ("二手折叠椅", "九成新，50 元自取。"),
        ])]
        self.assertCountEqual(ids("有邻居在出二手折叠椅吗", rows), ["1", "3"])
        self.assertEqual(ids("谁能借我一把折叠椅", rows), ["0"])
