"""Local conversation should never invent a storefront or act on a meal."""
import os
import unittest
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch
from uuid import uuid4

from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.testclient import TestClient

from agent_api import create_app
from agent_profile import load_profile
from agentflow import build_flow
from tests.test_delegation import delegation_settings, issue_test_token
from tests.test_flow import Tools


class CasualChatTests(unittest.TestCase):
    def setUp(self):
        self.ctx = Tools()
        self.graph = build_flow()
        self.memory = {}

    def ask(self, text):
        state = self.graph.invoke(dict(text=text, context=self.ctx, memory=self.memory))
        self.memory = state["memory"]
        return state["reply"]

    def assert_chat(self, body, keyword):
        self.assertEqual(body["kind"], "text")
        self.assertIn(keyword, body["text"])
        self.assertFalse(body["citations"])
        self.assertFalse(body.get("actions"))
        self.assertFalse(body.get("event"))
        self.assertNotRegex(body["text"], r"管理员|依据|查到了|已下单|\d+元")

    def test_local_only_including_lifestyle_and_followups(self):
        with patch("planner.MockPlanner.plan", side_effect=AssertionError("planner called")):
            for text, expected in [
                ("我想吃麦当劳", "麦当劳"), ("那附近哪有？", "地图"), ("有优惠吗", "优惠"),
                ("我想吃麦当劳，附近有吗？", "地图"), ("就想解解馋", "小食"),
                ("麦当劳汉堡多少钱", "价格"), ("帮我点麦当劳外卖", "没法"),
                ("今晚突然好想吃肯德基啊", "肯德基"), ("附近有KFC吗", "地图"),
                ("想来杯瑞幸", "咖啡"), ("我想喝奶茶", "奶茶"), ("我有点饿了", "饿"),
                ("今天上班好累", "累"), ("好无聊啊", "歌"), ("给我讲个笑话", "？"),
                ("今天天气怎么样", "逐小时"),
                ("今天好累呀，讲个笑话吧", "冰箱"), ("我好无聊，来个冷笑话", "冷静"),
                ("想吃披萨", "薄底"), ("我今晚不想做饭", "锅铲"),
            ]:
                with self.subTest(text=text):
                    self.assert_chat(self.ask(text), expected)
        self.assertEqual(self.ctx.calls, [])

    def test_other_profiles_do_not_inherit_casual_chat(self):
        profile = load_profile("after_sales")
        graph = build_flow(profile=profile)
        self.assertNotIn("casual_chat", graph.nodes)
        self.assertNotIn("麦当劳", graph.invoke(dict(text="我想吃麦当劳", memory={}, context=self.ctx))["reply"]["text"])
        self.assertIn("casual_chat", self.graph.nodes)

    def test_visible_posts_and_live_inventory_beat_chatter(self):
        self.ctx.visible_posts = Mock(return_value=[
            dict(postId="local", state="open", category="sams", title="麦当劳午餐拼单",
                 body="今天一起拼单", createdAt="2026-12-02T08:00:00+08:00")])
        self.ask("我想吃麦当劳")
        post = self.ask("邻居发过麦当劳拼单吗")
        self.assertEqual(post["postReferences"][0]["postId"], "local")
        self.ctx.visible_posts.assert_called_once()
        self.assertNotIn("chatBrand", self.memory)
        self.assertFalse(self.ask("小区菜单有麦当劳吗")["offers"])
        self.ctx.menu.append(dict(self.ctx.menu[0], title="麦当劳套餐", offerId="burger"))
        offers = self.ask("今天小区有麦当劳在售吗")
        self.assertEqual([r["offerId"] for r in offers["offers"]], ["burger"])
        self.assertEqual(self.ask("这份多少钱")["kind"], "offers")
        self.assertEqual(self.ask("我的订单")["kind"], "orders")

    def test_chat_does_not_hide_missing_policy_privacy_or_real_booking(self):
        self.ctx.hits = []
        self.assertEqual(self.ask("麦当劳拼单迟到一小时扣多少钱")["event"], "faq_unanswered")
        self.assertEqual(self.ask("查一下邻居的麦当劳订单")["kind"], "fallback")
        self.assert_chat(self.ask("我想吃麦当劳"), "麦当劳")
        self.assertEqual(self.ask("帮我订晚餐番茄牛腩饭两份")["kind"], "draft")
        self.assertEqual(self.ctx.calls.count(("draft", "m1", "dinner", 2)), 1)
        self.assert_chat(self.ask("麦当劳附近哪有"), "地图")
        self.assertEqual(self.memory["draftId"], "d1")

    def test_implicit_brand_can_move_to_a_different_source(self):
        self.ctx.visible_posts = Mock(return_value=[
            dict(postId=key, state="open", category="sams", title=title, body="一起拼单",
                 createdAt="2026-12-02T08:00:00+08:00")
            for key, title in [("m", "麦当劳拼单"), ("k", "肯德基拼单")]])
        self.ask("我想吃麦当劳")
        self.assert_chat(self.ask("那附近有吗"), "麦当劳")
        self.assert_chat(self.ask("想吃肯德基"), "肯德基")
        self.assertEqual([ref["postId"] for ref in self.ask("那邻居有拼单吗")["postReferences"]], ["k"])
        self.assertNotIn("chatBrand", self.memory)
        self.ask("我想吃麦当劳")
        self.assertFalse(self.ask("那小区里有吗")["offers"])
        self.assertNotIn("chatBrand", self.memory)
        self.assertTrue(self.ask("看看菜单")["offers"])

    def test_casual_choice_is_not_an_order_or_a_new_store(self):
        self.assert_chat(self.ask("我想吃麦当劳"), "麦当劳")
        self.assert_chat(self.ask("那还是来个汉堡吧"), "汉堡")
        self.assert_chat(self.ask("那附近有吗"), "麦当劳")
        self.assertFalse(self.ctx.calls)
        self.assertEqual(self.ask("还是看看今晚的菜单")["kind"], "offers")
        self.assertNotIn("chatBrand", self.memory)

    def test_brand_switch_expires_menu_and_rule_references(self):
        self.ctx.list_rules = Mock(return_value=[dict(docId="d", title="规则", version=1, section="节", quote="原文")])
        self.ask("小区规则")
        self.ask("我想吃麦当劳")
        self.assertFalse(self.ask("第一条")["citations"])
        self.ask("看看菜单")
        self.assert_chat(self.ask("想吃汉堡"), "汉堡")
        self.assertNotIn("candidateIds", self.memory)
        self.ask("帮我订晚餐番茄牛腩饭")
        self.assert_chat(self.ask("想吃麦当劳"), "麦当劳")
        self.assertNotEqual(self.ask("两份")["kind"], "draft")

    def test_signed_java_mode_mock(self):
        key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        area, user, chat = [str(uuid4()) for _ in range(3)]
        with TemporaryDirectory() as folder:
            env = dict(AGENT_MODE="java", AGENT_DATA_DIR=folder, LLM_PROVIDER="mock",
                       AGENT_SERVICE_TOKEN="synthetic-service-only", JAVA_SERVICE_TOKEN="synthetic-java-only",
                       JAVA_BASE_URL="http://localhost:8080", **delegation_settings(folder, key))
            with patch.dict(os.environ, env, clear=True), TestClient(create_app()) as client, \
                    patch("agent_api.JavaTools.visible_posts", return_value=[]) as posts, \
                    patch("agent_api.JavaTools.offers", return_value=[]) as menu, \
                    patch("agent_api.TurnContext.search_rules", side_effect=AssertionError("RAG called")):
                def send(text, conversation=chat):
                    response = client.post("/internal/v1/turns", headers={
                        "Authorization": "Bearer synthetic-service-only",
                        "X-Delegation-Token": issue_test_token(key, user, area, conversation),
                    }, json=dict(communityId=area, memberId=user, conversationId=conversation,
                                 messageId=str(uuid4()), text=text))
                    self.assertEqual(response.status_code, 200)
                    return response.json()
                self.assertEqual(client.get("/healthz").json()["mode"], "java")
                self.assert_chat(send("我想吃麦当劳"), "麦当劳")
                self.assert_chat(send("那附近有吗"), "地图")
                self.assert_chat(send("那还是来个汉堡吧"), "汉堡")
                self.assert_chat(send("麦当劳附近哪有"), "地图")
                self.assert_chat(send("那多少钱"), "价格")
                self.assert_chat(send("今天好累呀，讲个笑话吧"), "冰箱")
                self.assert_chat(send("想吃披萨"), "披萨")
                self.assert_chat(send("今天天气怎么样"), "天气")
                menu.assert_not_called()
                self.assertNotIn("麦当劳", send("多少钱", str(uuid4()))["text"])
                posts.assert_not_called()
                self.assertIn("帖子", send("邻居发过麦当劳拼单吗")["text"])
                posts.assert_called_once()
