"""Known-error regressions: the same noun can identify very different offers."""

import unittest
from datetime import date

from post_search import answer_posts, post_subject, refine_post_question


def post(key, title, body, category="idle"):
    return dict(postId=key, title=title, body=body, category=category, state="open",
                createdAt="2026-12-04T18:00:00+08:00")


class TopicEvidenceTests(unittest.TestCase):
    rows = [
        post("flat", "两居整套出租，附带车位", "月底可以入住。"),
        post("room", "次卧招室友", "只接受合租，不支持整租。"),
        post("parking", "地下车位出租", "整月出租给小区邻居。"),
        post("tenant", "求租整套两房", "想找房东直租。"),
        post("wantflat", "工作调动，想整租两居", "想在小区住一年。"),
        post("advice", "整租避坑攻略", "新租客看房可以参考这几条。"),
        post("recipe", "分享我的沙拉做法", "先把蔬菜洗净，沥干后再拌酱。"),
        post("seller", "今晚出售蔬菜沙拉", "喜欢清淡的可以订一份。不分享做法。", "meal"),
        post("learner", "求教沙拉怎么做", "有人能发一份沙拉食谱吗？"),
        post("buns", "分享菜谱：红糖馒头", "面团发好后分成小份，上锅蒸。"),
    ]

    def test_matching_role_and_subject(self):
        questions = [
            ("看看这周整租的房源", {"flat"}),
            ("邻居有整套出租的房子吗", {"flat"}),
            ("小区里有合租的房间吗", {"room"}),
            ("想搜大家分享的沙拉做法", {"recipe"}),
            ("谁发过红糖馒头的食谱", {"buns"}),
            ("有人分享过菜谱吗", {"recipe", "buns"}),
            ("有人分享过蒸鱼的做法吗", set()),
            ("过去十天有人卖过蔬菜沙拉吗", {"seller"}),
        ]
        for question, expected in questions:
            with self.subTest(question=question):
                _, refs = answer_posts(question, self.rows, today=date(2026, 12, 5))
                self.assertEqual({ref["postId"] for ref in refs}, expected)

    def test_empty_reply_names_the_requested_condition(self):
        for question, detail in (("看看这周整租的房源", "整租"), ("想搜大家分享的沙拉做法", "「沙拉」做法")):
            with self.subTest(question=question):
                text, refs = answer_posts(question, [], today=date(2026, 12, 5))
                self.assertIn(detail, text)
                self.assertFalse(refs)

    def test_date_followup_preserves_the_requested_kind(self):
        for question, expected in (
            ("看看这周整租的房源", "flat"),
            ("想搜大家分享的沙拉做法", "recipe"),
        ):
            with self.subTest(question=question):
                subject = post_subject(question)
                self.assertIsNotNone(subject)
                rewritten = refine_post_question("只看昨天发的呢", subject)
                self.assertIsNotNone(rewritten)
                _, refs = answer_posts(rewritten, self.rows, today=date(2026, 12, 5))
                self.assertEqual([ref["postId"] for ref in refs], [expected])

    def test_recipe_subject_with_unknown_qualifier_is_not_retained(self):
        self.assertIsNone(post_subject("想看大家分享的海盐荞麦粒沙拉做法"))

    def test_time_followup_retains_loan_or_history_and_compound_dish(self):
        for question, expected in (
            ("有邻居愿意借梯子吗", "借用梯子"),
            ("过去一周有人卖过蒜香鸡翅吗", "卖过蒜香鸡翅"),
        ):
            with self.subTest(question=question):
                rewritten = refine_post_question("只看今天新发的呢", post_subject(question))
                self.assertEqual(rewritten, "近一天" + expected)

    def test_pet_requirement_needs_positive_evidence_for_the_requested_room(self):
        rows = [post("dog", "次卧转租", "限住一人，可以带小狗。"),
                post("cat", "次卧转租", "仅可养猫，不允许养狗。"),
                post("other", "主卧转租", "可带狗。")]
        _, refs = answer_posts("现在有人转租能养狗的次卧吗", rows, today=date(2026, 12, 5))
        self.assertEqual([ref["postId"] for ref in refs], ["dog"])
