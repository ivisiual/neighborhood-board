import unittest
from datetime import date

from post_search import answer_posts


TODAY = date(2026, 12, 5)


def listing(post_id, title, body, **kw):
    return dict({"postId": post_id, "category": "idle", "state": "open",
                 "createdAt": "2026-12-04T11:00:00+08:00", "title": title, "body": body}, **kw)


class LoanEvidenceTest(unittest.TestCase):
    def references(self, question, rows):
        _, references = answer_posts(question, rows, today=TODAY)
        for ref in references:
            source = next(r for r in rows if r["postId"] == ref["postId"])
            self.assertTrue(ref["quote"] in source["body"] or ref["quote"] in source["title"])
        return [ref["postId"] for ref in references]

    def test_suffix_transfers_and_direct_name_pairs(self):
        # 覆膜、除湿 were not in the alias/suffix fitting corpus.
        for query, title in (("覆膜仪", "桌面覆膜机"), ("除湿器", "家用除湿机"),
                             ("电饭煲", "电饭锅"), ("插线板", "排插")):
            with self.subTest(query=query):
                rows = [listing("item", title + "可以外借", "周末自取。"),
                        listing("part", title + "的电源线可借", "只有线。"),
                        listing("wanted", "求借" + query, "我也想借一台。"),
                        listing("toy", "仿真" + title + "可以借", "道具展示用。"),
                        listing("sale", title + "九成新", "只卖不借。"),
                        listing("hidden", title + "可借", "同城自取。", state="hidden")]
                self.assertEqual(self.references("谁能借我一台" + query, rows), ["item"])

    def test_named_use_requires_public_positive_evidence(self):
        rows = [listing("ok", "小货架可借用", "可用来搬重物。"),
                listing("other", "轻便货架可借", "陈列用。"),
                listing("opposite", "折叠货架可借用", "不能用来搬箱子。"),
                listing("private", "仓储货架可借", "可以搬箱子，微信 abcdef。")]
        self.assertEqual(self.references("有谁能借我一个小货架搬箱子", rows), ["ok"])
        self.assertFalse(self.references("有谁能借我一个小货架推娃", rows))

    def test_weekend_v_material_and_checkout_state(self):
        self.assertFalse(self.references("周末谁能借我一台覆膜仪", [
            listing("wrongtime", "覆膜机可借", "仅限工作日可借，周末不行。")]))
        self.assertFalse(self.references("能借我一台红色覆膜仪吗", [
            listing("wrongcolour", "绿色覆膜机可借", "有需要的邻居可以拿去用。")]))
        self.assertFalse(self.references("过去三天谁外借过除湿器", [
            listing("old", "除湿机可借", "可借一晚。", createdAt="2026-11-20T11:00:00+08:00")]))

    def test_direct_lexical_match_must_also_pass_constraints(self):
        rows = [listing("battery", "照相机电池可借", "当天归还。"),
                listing("tripod", "相机三脚架可出借", "配照相机用。"),
                listing("wrongtime", "照相机可借", "仅工作日。"),
                listing("kit", "照相机附带三脚架可借", "周六可取。")]
        self.assertEqual(self.references("周末有邻居借我一台照相机吗", rows), ["kit"])
