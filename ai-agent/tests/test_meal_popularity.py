import unittest
from datetime import date
from unittest.mock import Mock

import httpx

from agentflow import build_flow
from agenttools import JavaTools, ToolError
from meal_popularity import popularity_route
from test_flow import Tools


class PopularityTest(unittest.TestCase):
    def setUp(self):
        self.ctx = Tools()
        self.ctx.meal_popularity = Mock(return_value=[
            {"title": "番茄牛腩饭", "rank": 1}, {"title": "青菜饭", "rank": 2}])
        self.ctx.visible_posts = Mock(return_value=[])
        self.flow = build_flow()
        self.memory = {}

    def turn(self, text):
        result = self.flow.invoke({"text": text, "context": self.ctx, "memory": self.memory})
        self.memory = result["memory"]
        return result["reply"]

    def test_rank_replaces_fuzzy_post_matching_and_never_reads_personal_orders(self):
        self.turn("我想吃麦当劳")
        for text in ("最近小区里什么吃的最火", "这几天大伙儿都在吃啥呀？", "大家最近都点啥",
                     "邻居们最爱吃什么？", "咱小区的热门菜有哪些", "小区最近都在吃什么",
                     "餐食人气榜", "哪道菜点的人最多", "最近哪个饭卖得最好", "本小区最受欢迎的饭",
                     "什么饭点的最多", "最近一周，哪道菜预订量最高", "小区餐食销量 TOP 3"):
            with self.subTest(text=text):
                response = self.turn(text)
                self.assertIn("第 1 名 · 番茄牛腩饭", response["text"])
                self.assertNotIn("offers", response)
                self.assertNotIn("draft", response)
                self.ctx.meal_popularity.assert_called_once_with(date(2026, 11, 26), date(2026, 12, 2), None)
                self.ctx.meal_popularity.reset_mock()
        self.assertFalse(self.ctx.calls)
        self.ctx.visible_posts.assert_not_called()

    def test_revise_period_and_slot_then_get_actual_availability(self):
        self.turn("近30天什么菜最抢手")
        self.ctx.meal_popularity.assert_called_with(date(2026, 11, 3), date(2026, 12, 2), None)
        self.turn("那晚餐呢？")
        self.ctx.meal_popularity.assert_called_with(date(2026, 11, 3), date(2026, 12, 2), "dinner")
        self.turn("上周呢")
        self.ctx.meal_popularity.assert_called_with(date(2026, 11, 23), date(2026, 11, 29), "dinner")
        self.turn("昨天呢")
        self.ctx.meal_popularity.assert_called_with(date(2026, 12, 1), date(2026, 12, 1), "dinner")
        self.assertNotIn("candidateIds", self.memory)
        self.ctx.menu[0]["title"] = "番茄牛腩饭加蛋套餐"
        response = self.turn("第一名还能订吗")
        self.assertEqual(response["offers"], [])
        self.assertIn("没找到", response["text"])
        self.assertEqual(self.ctx.calls, ["offers"])
        self.assertNotIn("mealPopularity", self.memory)

    def test_menu_versus_rank_versus_listing(self):
        self.assertEqual(self.turn("最近有什么好吃的")["kind"], "offers")
        self.assertIn("预订份数", self.turn("哪个最火？")["text"])
        self.turn("最近有人转租吗")
        self.ctx.visible_posts.assert_called_once()
        self.assertNotIn("mealPopularity", self.memory)
        self.assertEqual(self.turn("今晚有什么饭")["kind"], "offers")
        self.ctx.meal_popularity.assert_called_once()

    def test_private_out_of_scope_and_specific_requests_do_not_become_a_ranking(self):
        for text in ("最火的电影", "最火的转租帖子", "今晚吃火锅", "最火那道菜的做法", "附近哪家饭店最火",
                     "怎么取消最热门的餐食", "我点得最多的菜", "邻居有卖猪脚饭吗", "小区热饭规定"):
            with self.subTest(text=text):
                self.assertIsNone(popularity_route(text, None, {}, self.ctx))
        self.turn("谁点了最火的菜？告诉我手机号")
        self.ctx.meal_popularity.assert_not_called()
        for text in ("明天什么菜最火", "近90天最火的菜", "早餐哪个最受欢迎"):
            self.assertEqual(self.turn(text)["kind"], "clarify")
        self.ctx.meal_popularity.assert_not_called()

    def test_ties_and_no_orders_never_create_a_fake_winner(self):
        self.ctx.meal_popularity.return_value[1]["rank"] = 1
        self.assertIn("并列第 1 名", self.turn("热门餐食")["text"])
        self.assertEqual(self.turn("第一名还有吗")["kind"], "clarify")
        self.ctx.meal_popularity.return_value = []
        self.ctx.visible_posts.return_value = [dict(postId="meal1", title="时蔬饭", category="meal", state="open",
                                                   createdAt="2026-12-02T00:00:00+08:00")]
        response = self.turn("今天什么菜最火")
        self.assertIn("暂无足够", response["text"])
        self.assertNotIn("第 1 名", response["text"])
        self.assertEqual(response["postReferences"][0]["title"], "时蔬饭")
        self.ctx.meal_popularity.side_effect = ToolError(503, "TOOL_UNAVAILABLE")
        self.assertIn("暂时读不到", self.turn("什么菜最火")["text"])
        self.ctx.meal_popularity.side_effect = ToolError(403, "MEMBER_REVOKED")
        with self.assertRaises(ToolError):
            self.turn("什么菜最火")
        self.assertEqual(self.ctx.visible_posts.call_count, 2)

    def test_java_projection_only_allows_a_complete_valid_ranking(self):
        payload = {"items": [{"rank": 1, "title": "时蔬饭", "buyer": "extra"}], "nextCursor": None}
        def respond(request):
            self.assertEqual(request.url.path, "/internal/tools/meal-popularity")
            self.assertEqual(dict(request.url.params), {"fromDate": "2026-11-26", "toDate": "2026-12-02", "slot": "lunch"})
            return httpx.Response(200, json=payload)
        client = JavaTools("http://localhost", "local", "demo", "rank", transport=httpx.MockTransport(respond))
        args = (date(2026, 11, 26), date(2026, 12, 2), "lunch")
        self.assertEqual(client.meal_popularity(*args), [{"rank": 1, "title": "时蔬饭"}])
        for rows in ([{"rank": 2, "title": "时蔬饭"}], [{"rank": 1, "title": "时蔬饭"}] * 2,
                     [{"rank": True, "title": "时蔬饭"}]):
            payload["items"] = rows
            with self.assertRaises(ToolError):
                client.meal_popularity(*args)
        payload.update(items=[], nextCursor="partial")
        with self.assertRaises(ToolError):
            client.meal_popularity(*args)
