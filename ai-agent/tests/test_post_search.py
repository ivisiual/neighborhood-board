import json
import unittest
from datetime import date
from pathlib import Path

from post_search import answer_posts, is_historical_question, post_subject, post_window, refine_post_question


SUITE = json.loads((Path(__file__).resolve().parents[1] / "profiles/meal_ordering/eval/post_retrieval.json").read_text())
TODAY = date.fromisoformat(SUITE["today"])


class ResidentPostSearchTests(unittest.TestCase):
    def test_public_evidence_direction_dates_and_abstention(self):
        for case in SUITE["cases"]:
            with self.subTest(question=case["question"]):
                text, refs = answer_posts(case["question"], SUITE["posts"], today=TODAY)
                self.assertCountEqual([r["postId"] for r in refs], case["relevant"])
                for ref in refs:
                    source = next(row for row in SUITE["posts"] if row["postId"] == ref["postId"])
                    self.assertIn(ref["title"], text)
                    self.assertTrue(ref["quote"] in source["body"] or ref["quote"] in source["title"])
                    self.assertIn(ref["quote"], text)
                if not refs:
                    self.assertIn("没找到", text)

    def test_past_meal_lists_publication_and_supply_dates_separately(self):
        rows = [dict(SUITE["posts"][0], serviceDate="2026-11-30")]
        text, refs = answer_posts("过去十天有人卖过猪脚饭吗", rows, today=TODAY)
        self.assertEqual(len(refs), 1)
        self.assertIn("2026-11-26 发布", text)
        self.assertIn("供餐日 2026-11-30", text)

    def test_only_safe_public_excerpts_are_quoted(self):
        post = dict(SUITE["posts"][5], body="自取范围在北门。微信 ABC803。住在2栋706室。电话 13800001111。塑料杯还没拆封。")
        text, refs = answer_posts("谁有闲置塑料杯", [post], today=TODAY)
        self.assertEqual(refs[0]["quote"], "塑料杯还没拆封")
        for private in ("ABC803", "2栋", "706室", "13800001111"):
            self.assertNotIn(private, text)
        other = dict(post, category="meal", title="今日供餐", body="本期不供应猪脚饭。红烧鸡腿可订。")
        self.assertFalse(answer_posts("过去十天有人卖过猪脚饭吗", [other], today=TODAY)[1])
        for bad in (dict(post, title="塑料杯到2栋706室领"), dict(post, state="hidden"),
                    dict(post, createdAt="invalid"), dict(post, createdAt=None)):
            self.assertFalse(answer_posts("闲置塑料杯", [bad], today=TODAY)[1])
        text, refs = answer_posts("有空气炸锅吗", [], today=TODAY, complete=False)
        self.assertIn("部分", text)
        self.assertEqual(refs, [])

    def test_publication_windows_use_local_calendar_and_preserve_history(self):
        self.assertEqual(post_window("过去十天卖过什么", TODAY), (date(2026,11,26), TODAY))
        self.assertEqual(post_window("最近有人转租吗", TODAY), (date(2026,11,29), TODAY))
        self.assertEqual(post_window("上个月发的", TODAY), (date(2026,11,1), date(2026,11,30)))
        self.assertEqual(post_window("今天想减肥", TODAY), (None, TODAY))
        q = refine_post_question("那近三天呢？", post_subject("过去十天有没有人卖过猪脚饭"))
        self.assertTrue(is_historical_question(q))
        self.assertEqual(post_window(q, TODAY), (date(2026,12,3), TODAY))
        self.assertFalse(answer_posts(q, SUITE["posts"], today=TODAY)[1])
        q = refine_post_question("只看今天发布的呢？", post_subject("近十天有人卖过番茄牛腩饭吗？"))
        self.assertIn("番茄牛腩饭", q)
        self.assertEqual(post_window(q, TODAY), (TODAY, TODAY))
        tomato = dict(SUITE["posts"][0], title="番茄牛腩饭", postId="tomato", createdAt="2026-12-05T02:00:00Z")
        potato = dict(tomato, title="土豆焖牛腩饭", postId="potato")
        self.assertEqual([ref["postId"] for ref in answer_posts(q, [tomato, potato], today=TODAY)[1]], ["tomato"])
        q = refine_post_question("最近呢", post_subject("最近有人转租吗"))
        self.assertEqual([ref["postId"] for ref in answer_posts(q, SUITE["posts"], today=TODAY)[1]], ["rent"])
        self.assertIsNone(refine_post_question("那明天天气怎么样", "猪脚饭"))
        self.assertIsNone(post_subject("微信ABC123，谁有塑料杯"))
        self.assertIsNone(post_subject("找到那个姓李的人了吗"))

    def test_weight_goal_can_follow_food_then_switch_to_activity(self):
        both = post_subject("今天想减肥")
        food = refine_post_question("我想先看看吃的吧", both)
        text, refs = answer_posts(food, SUITE["posts"], today=TODAY)
        self.assertEqual([ref["postId"] for ref in refs], ["greens"])
        self.assertNotIn("运动搭子", text)
        sport = refine_post_question("那运动搭子呢", post_subject(food))
        self.assertEqual([ref["postId"] for ref in answer_posts(sport, SUITE["posts"], today=TODAY)[1]], ["jog"])
        self.assertIsNone(refine_post_question("吃的", "找房转租"))
        self.assertIsNone(refine_post_question("先给我订两份轻食", both))

    def test_date_updates_keep_room_constraints_and_previous_history(self):
        def listing(key, title, body, state="open"):
            return dict(postId=key, title=title, body=body, state=state, category="idle",
                        createdAt="2026-12-05T10:00:00+08:00")

        rows = [listing("accessible", "朝南一居室出租", "带电梯，房东允许养狗。"),
                listing("stairs", "朝南单间转租", "无电梯，房东不接受养狗。"),
                listing("closed", "原转租房已租出", "先前出租给邻居。", state="closed")]
        for question in ("带电梯的房子转租吗", "找租客的房子要能养狗"):
            subject = post_subject(question)
            next_query = refine_post_question("只看今天发布的呢", subject)
            self.assertEqual([r["postId"] for r in answer_posts(next_query, rows, today=TODAY)[1]], ["accessible"])
        subject = post_subject("过去有人转租过吗")
        updated = refine_post_question("那近三天呢", subject)
        self.assertTrue(is_historical_question(updated))
        self.assertIn("closed", [r["postId"] for r in answer_posts(updated, rows, today=TODAY)[1]])
        self.assertIsNone(post_subject("只查靠中心小学的出租房源"))

    def test_giver_seeker_finder_and_borrower_are_separate(self):
        def ids(question, entries):
            rows = [dict(SUITE["posts"][5], postId=str(i), title=t, body=b) for i, (t, b) in enumerate(entries)]
            return [r["postId"] for r in answer_posts(question, rows, today=TODAY)[1]]

        books = [("绘本赠送", "免费自取"), ("求购绘本", "想买一套。"), ("二手绘本出售", "整套五十。")]
        self.assertEqual(ids("有没有邻居送绘本", books), ["0"])
        self.assertEqual(ids("有没有人求购绘本", books), ["1"])
        drill = [("电钻可短借", "当天归还。"), ("求借电钻", "我需要打孔。")]
        keys = [("捡到钥匙一串", "请失主核对。"), ("寻物：丢了钥匙", "请帮忙留意。")]
        for question, entries, expected in (("有住户想借电钻吗", drill, ["1"]), ("有谁在出借电钻", drill, ["0"]),
                                            ("我捡到了钥匙，谁丢了？", keys, ["1"]), ("我丢了钥匙，谁捡到了", keys, ["0"])):
            revised = refine_post_question("近两天呢", post_subject(question))
            self.assertIsNotNone(revised, question)
            self.assertEqual(ids(revised, entries), expected)
        activities = [("上午约伴骑行", "周六一起出发。"), ("骑行装备闲置", "头盔出售。")]
        self.assertEqual(ids("有邻居约骑行吗", activities), ["0"])

    def test_generic_catalog_and_valid_source_limit(self):
        base = dict(SUITE["posts"][5], title="折叠小书桌", body="桌面完整，搬家转让")
        data = [dict(base, postId=str(i)) for i in range(5)]
        self.assertEqual(len(answer_posts("有没有邻居转让折叠书桌", data, today=TODAY)[1]), 3)
        self.assertEqual(len(answer_posts("闲置折叠书桌", [base, base], today=TODAY)[1]), 1)
        _, refs = answer_posts("想找个运动搭子", SUITE["posts"], today=TODAY)
        self.assertEqual([r["postId"] for r in refs], ["jog"])
