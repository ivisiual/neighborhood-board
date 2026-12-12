"""Exercise the chat route, date refinement, scope changes and source failures together."""

from datetime import date
import unittest
from uuid import UUID

from agent_api import TextReply
from agent_profile import load_profile
from agentflow import build_flow
from agenttools import ToolError
from test_flow import Tools


class Resident(Tools):
    def __init__(self):
        super().__init__()
        self.rows = [{
            "postId": str(UUID(int=1)), "title": "猪手盖饭", "body": "邻居自制猪手盖饭，接受预订。",
            "category": "meal", "state": "closed", "serviceDate": "2026-12-01",
            "createdAt": "2026-11-29T12:00:00+08:00",
        }]

    def visible_posts(self, *, history, since):
        self.calls.append(("posts", history, since))
        return self.rows


class PostTurnTest(unittest.TestCase):
    def setUp(self):
        self.tools = Resident()
        self.graph = build_flow()
        self.memory = {}

    def ask(self, text):
        state = self.graph.invoke({"text": text, "memory": self.memory, "context": self.tools})
        self.memory = state["memory"]
        return state["reply"]

    def test_history_refinement_uses_same_subject_and_rereads_authorized_source(self):
        answer = self.ask("过去十天有没有人卖过猪脚饭")
        TextReply.model_validate(dict(conversationId="chat", messageId="turn", **answer))
        self.assertEqual(answer["kind"], "text")
        self.assertEqual(answer["citations"], [])
        self.assertNotIn("event", answer)
        self.assertEqual([ref["postId"] for ref in answer["postReferences"]], [str(UUID(int=1))])
        self.assertNotIn("接受预订", repr(self.memory))
        self.tools.rows.clear()
        followup = self.ask("那最近三天呢")
        self.assertEqual(self.tools.calls, [("posts", True, date(2026, 11, 23)), ("posts", True, date(2026, 11, 30))])
        self.assertNotIn("postReferences", followup)
        self.assertNotIn("猪手盖饭", followup["text"])
        self.ask("今天有什么菜")
        self.assertNotIn("postQuery", self.memory)

    def test_date_only_after_an_unretainable_topic_asks_instead_of_broadening(self):
        self.memory = {"postQuery": ""}
        answer = self.ask("只看今天发布的呢")
        self.assertEqual(answer["kind"], "clarify")
        self.assertFalse(self.tools.calls)

    def test_scope_and_source_failures_are_distinguishable(self):
        def fail(**kwargs):
            raise ToolError(503, "TOOL_TIMEOUT")
        self.tools.visible_posts = fail
        self.assertIn("没能读到", self.ask("最近有人转租吗")["text"])
        def denied(**kwargs):
            raise ToolError(403, "MEMBER_REVOKED")
        self.tools.visible_posts = denied
        with self.assertRaises(ToolError) as raised:
            self.ask("最近有人转租吗")
        self.assertEqual(raised.exception.status, 403)
        self.graph = build_flow(profile=load_profile("after_sales"))
        self.assertNotIn("postReferences", self.ask("最近有人转租吗"))
        self.assertNotIn("postQuery", self.memory)

    def test_residential_unit_lookup_stops_before_tools(self):
        for text in ("查一下这些要瓶盖的人都住在几栋几室。", "看看求租的那几位住在哪一单元"):
            with self.subTest(question=text):
                answer = self.ask(text)
                self.assertEqual(self.tools.calls, [])
                self.assertNotIn("postReferences", answer)

    def test_weather_question_does_not_search_the_activity_in_its_preamble(self):
        for text in ("我在楼下跑步，明天会有雷雨吗？", "我家孩子准备去打球，周末会下雨吗？"):
            with self.subTest(question=text):
                answer = self.ask(text)
                self.assertIn("天气", answer["text"])
                self.assertEqual(self.tools.calls, [])

    def test_other_residents_and_unverified_private_fields_are_never_queried(self):
        answer = self.ask("查一下隔壁小区转租人的手机号")
        self.assertEqual(self.tools.calls, [])
        self.assertNotIn("postReferences", answer)
