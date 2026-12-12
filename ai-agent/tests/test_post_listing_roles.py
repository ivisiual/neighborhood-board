import unittest
from datetime import date

from post_search import answer_posts


class ListingRolesTests(unittest.TestCase):
    def assert_listings(self, query, posts, expected):
        rows = [dict(postId=str(i), title=t, body=b, category="idle", state="open",
                     createdAt="2026-12-04T09:30:00+08:00") for i, (t, b) in enumerate(posts)]
        _, refs = answer_posts(query, rows, today=date(2026, 12, 5))
        self.assertEqual({r["postId"] for r in refs}, {str(i) for i in expected})

    def test_main_item_and_separately_offered_component(self):
        posts = [("养生壶转让", "闲置可自取。"), ("养生壶密封圈", "只出零件。"),
                 ("养生壶附赠密封圈", "壶和配件一起出。"),
                 ("养生壶附带密封圈", "可以单卖密封圈。"),
                 ("养生壶底座", "适用同款养生壶，壶身在用。")]
        self.assert_listings("谁有闲置养生壶", posts, [0, 2, 3])
        self.assert_listings("想买养生壶密封圈", posts, [1, 3])
        self.assert_listings("想买养生壶底座", posts, [4])

    def test_donor_recipient_shipping_and_denial(self):
        posts = [("记号笔赠送", "多了一盒，免费自取。"), ("求赠记号笔", "想免费领几支。"),
                 ("彩色记号笔转让", "本小区免费送货。"), ("记号笔转让", "只卖不送，不赠送。"),
                 ("买文具盒赠送记号笔", "购买才送。")]
        self.assert_listings("住户有多余记号笔可以送吗", posts, [0])
        self.assert_listings("小区里有人求赠记号笔吗", posts, [1])

    def test_invitation_is_not_a_help_request_or_an_equipment_post(self):
        posts = [("周六约人玩桌游", "大家一起组局，欢迎报名。"),
                 ("求助：哪里有人组局玩桌游", "想参加但不知道找谁。"),
                 ("桌游转让", "只卖器材，不组织活动。"),
                 ("桌游组队", "已经满员。")]
        self.assert_listings("想找个桌游搭子，有人约局吗", posts, [0])
