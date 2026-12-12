import unittest
from unittest.mock import patch

import post_semantic

from post_intent import is_weather_forecast, should_search_posts


class PostIntentTest(unittest.TestCase):
    def test_resident_acceptance_queries_use_post_retrieval(self):
        for text in ("今天想减肥", "过去十天有没有人卖过猪脚饭", "有没有人有闲置塑料杯", "最近有人转租吗"):
            with self.subTest(text=text):
                self.assertTrue(should_search_posts(text))

    def test_weather_forecasts_and_publishing_do_not_invoke_post_search(self):
        for text in ("看看今晚上会不会下大雨", "明天会不会晴天", "这周末有雷阵雨吗"):
            with self.subTest(text=text):
                self.assertTrue(is_weather_forecast(text))
                self.assertFalse(should_search_posts(text))
        for text in ("帮我把旧折叠桌和剩下的四把椅子的转让说明发出去",
                     "请将这条求租的消息贴到公告栏", "我想把闲置电扇挂上去"):
            with self.subTest(text=text):
                self.assertFalse(should_search_posts(text))
        for text in ("有没有邻居发过暴雨积水的帖子", "帮我找有人发布过的台风停水消息"):
            with self.subTest(text=text):
                self.assertFalse(is_weather_forecast(text))
                self.assertTrue(should_search_posts(text))

    def test_core_installation_still_routes_without_a_local_encoder(self):
        post_semantic._runtime.cache_clear()
        self.addCleanup(post_semantic._runtime.cache_clear)
        with patch.object(post_semantic, "load_encoder", side_effect=FileNotFoundError):
            self.assertTrue(should_search_posts("今天想减肥"))
            self.assertFalse(should_search_posts("下午好呀"))

    def test_public_subject_does_not_override_scope_or_action(self):
        for text in ("有没有人有闲置塑料杯？给我卖家的手机号", "租房帖主住几栋",
                     "帮我下单猪脚饭", "我的订单", "替我发布房源", "查查邻居的发帖记录",
                     "替我挂出去那条转租启事", "帮我发个帖子说我想转租", "发闲置帖有什么规定", "吃减肥药能治疗糖尿病吗"):
            with self.subTest(text=text):
                self.assertFalse(should_search_posts(text))

    def test_disagreement_uses_one_embedding_for_both_semantic_votes(self):
        # At zero margin only the current semantic head would vote to search.
        # A positive old lexical vote provides the missing second vote.
        from unittest.mock import Mock
        encoder = Mock()
        encoder.encode.return_value = [0.0]
        heads = {"v1": {"weights": [1.0], "bias": 0, "margin_threshold": 1.4},
                 "v2": {"weights": [1.0], "bias": 0, "margin_threshold": -0.2}}
        with patch.dict("os.environ", {"AGENT_POST_INTENT_BACKEND": "auto"}), patch.object(post_semantic, "_runtime", return_value=(encoder, heads)):
            self.assertFalse(post_semantic.semantic_posts("找读书会", version="agreement"))
            self.assertTrue(post_semantic.semantic_posts("找读书会", version="agreement", old_lexical_vote=True))
            encoder.encode.return_value = [0.2]
            self.assertTrue(post_semantic.semantic_posts("找读书会", version="agreement"))
        self.assertEqual(encoder.encode.call_count, 3)
