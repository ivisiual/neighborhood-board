"""Reference resolution across real graph turns and scoped HTTP checkpoints."""
import os
import unittest
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch
from uuid import uuid4

from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.testclient import TestClient
from langchain_core.messages import AIMessage, HumanMessage

from agent_api import create_app
from agentflow import build_flow
from agent_profile import load_profile
from post_search import answer_posts, post_subject, refine_post_question
from tests.test_delegation import delegation_settings, issue_test_token
from tests.test_dialogue import play
from tests.test_flow import Tools


class ContextRouting(unittest.TestCase):
    def test_java_mode_uses_only_indexed_publications_and_member_scoped_choices(self):
        key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        community, member, conversation = [str(uuid4()) for _ in range(3)]
        with TemporaryDirectory() as directory:
            env = dict(AGENT_MODE="java", JAVA_BASE_URL="http://localhost:8080",
                       AGENT_DATA_DIR=directory, LLM_PROVIDER="mock",
                       AGENT_SERVICE_TOKEN="synthetic-service-only", JAVA_SERVICE_TOKEN="synthetic-java-only",
                       AGENT_INDEX_TOKEN="synthetic-index-only", **delegation_settings(directory, key))
            with patch.dict(os.environ, env, clear=True), TestClient(create_app()) as client:
                def ask(text, user=member, area=community):
                    response = client.post("/internal/v1/turns", headers={
                        "Authorization": "Bearer synthetic-service-only",
                        "X-Delegation-Token": issue_test_token(key, user, area, conversation),
                    }, json=dict(communityId=area, memberId=user, conversationId=conversation,
                                 messageId=str(uuid4()), text=text))
                    self.assertEqual(response.status_code, 200)
                    return response.json()

                self.assertFalse(ask("小区规则")["citations"])
                index = {"Authorization": "Bearer synthetic-index-only"}
                for n in range(1, 6):
                    url = f"/internal/v1/knowledge/{community}/{uuid4()}"
                    doc = dict(version=1, title=f"已发布文档{n}",
                               sections=[dict(section="简介", text=f"仅测试用的原文{n}")])
                    self.assertEqual(client.put(url, json=doc, headers=index).json()["state"], "ready")
                self.assertEqual(len(ask("社区规则")["citations"]), 4)
                self.assertFalse(ask("第一条", user=str(uuid4()))["citations"])
                self.assertFalse(ask("社区规则", area=str(uuid4()))["citations"])
                self.assertEqual(ask("下一页")["citations"][0]["title"], "已发布文档5")
                self.assertEqual(ask("第五条")["text"], "仅测试用的原文5")
                response = client.delete(url, headers=index, params={"version": 1})
                self.assertEqual(response.json()["state"], "withdrawn")
                current = ask("第五条")
                self.assertNotIn("原文5", str(current))
                self.assertEqual(len(current["citations"]), 4)

    def test_booking_quantity_is_not_a_directory_number(self):
        graph, ctx = build_flow(), Tools()
        ctx.list_rules = Mock(return_value=[dict(docId="d", title="指南", version=1, section="说明", quote="原文")])
        memory = {}
        for text in ("帮我订晚餐番茄牛腩饭", "社区规则", "第一条", "两份"):
            state = graph.invoke(dict(text=text, context=ctx, memory=memory))
            memory = state["memory"]
        self.assertEqual(state["reply"]["kind"], "draft")
        self.assertEqual(ctx.calls.count(("draft", "m1", "dinner", 2)), 1)

    def test_fifth_publication_and_back_navigation_use_absolute_numbers(self):
        profile = load_profile("meal_ordering")
        profile.documents = [
            {"id": f"test{i}", "title": f"指南{i}", "sections": [{"section": "简介", "text": f"说明{i}"}]}
            for i in range(1, 7)
        ]
        results = play(profile, [{"text": q} for q in
                       ("社区规则", "下一页", "第5条", "下一条", "上一页", "第五份")])
        pages = [r["body"] for r in results]
        self.assertIn("下一页", pages[0]["text"])
        self.assertIn("5. 指南5", pages[1]["text"])
        self.assertEqual([len(p["citations"]) for p in pages], [4, 2, 1, 1, 4, 1])
        self.assertEqual([pages[i]["text"] for i in (2, 3, 5)], ["说明5", "说明6", "说明5"])

    def test_directory_does_not_need_a_planner_and_preserves_display_order(self):
        for text in ("社区规则", "小区规则", "我们小区的规定", "社区规则目录"):
            with self.subTest(text=text), patch("planner.MockPlanner.plan", side_effect=AssertionError):
                turns = play("meal_ordering", [{"text": q} for q in
                             (text, "帮我看看第 2 条", "下一条呢", "再讲讲第一条吧")])
                cards = turns[0]["body"]["citations"]
                self.assertGreaterEqual(len(cards), 3)
                for turn, index in zip(turns[1:], (1, 2, 0)):
                    self.assertEqual(turn["body"]["citations"], [cards[index]])

    def test_jumps_past_two_pages_and_invalid_positions(self):
        profile = load_profile("meal_ordering")
        profile.documents = [
            {"id": f"doc{i}", "title": f"指南{i:02d}", "sections": [{"section": "摘要", "text": f"内容{i}"}]}
            for i in range(1, 12)
        ]
        results = play(profile, [{"text": q} for q in
                        ("小区规则", "第十条", "下一条", "第十二条", "下一页", "上一页", "第4条", "下一条")])
        pages = [r["body"] for r in results]
        self.assertEqual([p["text"] for p in pages[1:3]], ["内容10", "内容11"])
        self.assertIn("没有", pages[3]["text"])
        self.assertEqual([len(p["citations"]) for p in pages[3:6]], [3, 3, 4])
        self.assertEqual([p["text"] for p in pages[-2:]], ["内容4", "内容5"])

    def test_reference_expires_on_topic_switch_and_is_scoped_to_conversation(self):
        result = play("meal_ordering", [
            {"text": "社区规则"}, {"text": "第二条", "conversation": "other"},
            {"text": "第二条"}, {"text": "管理员是谁"}, {"text": "第二条"},
        ])
        self.assertEqual([bool(r["body"]["citations"]) for r in result],
                         [True, False, True, False, False])

    def test_message_window_keeps_only_safe_references_and_rechecks_publication(self):
        graph = build_flow()
        ctx = Tools()
        card = dict(docId="club", title="活动守则", section="报名", version=2, quote="当日下午报名")
        ctx.list_rules = Mock(side_effect=[[card], []])
        first = graph.invoke(dict(text="小区规则", context=ctx, memory={}))
        self.assertEqual([type(msg) for msg in first["messages"]], [HumanMessage, AIMessage])
        self.assertNotIn(card["quote"], str(first["memory"]))
        second = graph.invoke({**first, "text": "第一条"})
        self.assertEqual([type(msg) for msg in second["messages"]], [AIMessage, HumanMessage, AIMessage])
        self.assertNotIn(card["quote"], str(second["messages"]))
        self.assertFalse(second["reply"]["citations"])
        self.assertNotIn("ruleChoices", second["memory"])

    def test_post_followup_does_not_reactivate_a_previous_directory(self):
        ctx = Tools()
        ctx.list_rules = Mock(return_value=[dict(docId="local", version=1, title="社区守则",
                                                section="说明", quote="当天可报名")])
        ctx.visible_posts = Mock(return_value=[])
        graph = build_flow()
        memory = {}
        for text in ("小区规则", "过去十天有没有人卖过猪脚饭", "要是只看近三天呢？", "第一条"):
            state = graph.invoke(dict(text=text, memory=memory, context=ctx))
            memory = state["memory"]
        self.assertEqual(ctx.list_rules.call_count, 1)
        self.assertEqual(ctx.visible_posts.call_count, 2)
        self.assertFalse(state["reply"]["citations"])
        self.assertNotIn("search", ctx.calls)

    def test_peer_experience_and_official_information_use_different_sources(self):
        ctx = Tools()
        ctx.visible_posts = Mock(return_value=[dict(postId="a", title="骑车取餐固定汤盒的经验",
                                                    body="先把餐盒放进袋子再固定。", category="idle",
                                                    state="open", createdAt="2026-12-02T09:30:00+08:00")])
        graph = build_flow()
        result = graph.invoke(dict(text="有邻居写过骑车取餐怎样固定汤盒吗？想看原帖", context=ctx, memory={}))
        self.assertEqual([p["postId"] for p in result["reply"]["postReferences"]], ["a"])
        for text in ("想看邻居写过的取餐规定，找一下原文", "帮我找邻居写过的原帖和手机号"):
            graph.invoke(dict(text=text, context=ctx, memory=result["memory"]))
        ctx.visible_posts.assert_called_once()

    def test_matched_entities_keep_their_constraints_on_date_changes(self):
        examples = [
            ("梅花扳手有人能借我用一晚吗", "梅花扳手可借", "梅花扳手可借，仅限白天"),
            ("我刚学编织，有邻居约着一起吗", "编织一起练习", "编织一起练习，只收熟手"),
            ("邻居分享过怎么更换净水器滤芯吗", "净水器换滤芯步骤", "净水器清理滤芯步骤"),
            ("上周附近有人卖过南瓜饼吗", "南瓜饼出售", "南瓜饼做法分享"),
        ]
        today = Tools().today()
        for question, good, bad in examples:
            with self.subTest(text=question):
                rows = [dict(title=title, body="", postId=title, state="open", category="idle",
                             createdAt=today.isoformat() + "T09:30:00+08:00") for title in (good, bad)]
                updated = refine_post_question("那就只看今天刚贴出来的呢？", post_subject(question))
                self.assertIsNotNone(updated)
                _, refs = answer_posts(updated, rows, today=today)
                self.assertEqual([p["title"] for p in refs], [good])
