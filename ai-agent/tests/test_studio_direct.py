"""Exercise the studio's explicit, tool-free Responses mode without any network calls."""
import json
import os
import tempfile
import unittest
from unittest.mock import patch

import httpx
from fastapi.testclient import TestClient

from planner import DEFAULT_OPENAI_MODEL
from studio import create_studio


class StudioDirectTest(unittest.TestCase):
    def setUp(self):
        root = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.dict(os.environ, LLM_PROVIDER="openai", LLM_MODEL="",
                                     LLM_API_KEY="synthetic-test-key", LLM_TIMEOUT="12"))
        self.send = self.enterContext(patch.object(httpx.AsyncClient, "send"))
        self.send.side_effect = self.respond
        self.client = self.enterContext(TestClient(create_studio(root, vectors=False),
                                        base_url="http://localhost", headers={"X-Studio": "local"}))
        self.url = "/api/meal_ordering/chat"
        self.answer = "这是模型的直接答复。\n保留分行。"
        self.status = "completed"

    def respond(self, request, **_):
        return httpx.Response(200, request=request, json={
            "status": self.status,
            "output": [{"type": "message", "role": "assistant",
                        "content": [{"type": "output_text", "text": self.answer}]}],
            "usage": {"input_tokens": 34, "output_tokens": 12, "total_tokens": 46},
        })

    def ask(self, text, **options):
        return self.client.post(self.url, json={"session": "a", "text": text, "live": True,
                                                "direct": True, **options})

    def last_request(self):
        return json.loads(self.send.call_args.args[0].content)

    def test_requires_live_and_excludes_other_modes(self):
        for flags in ({"live": False}, {"modelDebug": True}, {"generate": True},
                      {"direct": "true"}, {"direct": 1}):
            with self.subTest(flags=flags):
                self.assertEqual(self.ask("测试", **flags).status_code, 422)
        missing = self.client.post(self.url, json={"session": "a", "text": "测试", "direct": True})
        self.assertEqual(missing.status_code, 422)
        self.send.assert_not_called()

    def test_direct_uses_raw_user_message_once_without_tools_or_trace_echo(self):
        text = "今晚有什么饭？请用两句话回答。"
        body = self.ask(text).json()
        self.send.assert_called_once()
        request = self.last_request()
        self.assertEqual(request["model"], DEFAULT_OPENAI_MODEL)
        self.assertIs(request["store"], False)
        self.assertEqual(request["input"], [{"role": "user", "content": text}])
        self.assertNotIn("tools", request)
        self.assertNotIn("tool_choice", request)
        self.assertEqual(body["reply"]["text"], self.answer)
        trace = body["trace"]
        self.assertTrue(trace["planner"]["direct"])
        self.assertEqual(trace["tools"], [])
        self.assertEqual(trace["hits"], [])
        call, = trace["planner"]["calls"]
        self.assertEqual(call["name"], "direct_chat")
        self.assertEqual(call["status"], "ok")
        self.assertEqual(call["usage"]["total"], 46)
        self.assertEqual(set(call["input"]), {"turns"})
        self.assertIsNone(call["result"])
        encoded = json.dumps(trace, ensure_ascii=False)
        for private in (text, self.answer.splitlines()[0], "synthetic-test-key"):
            self.assertNotIn(private, encoded)

    def test_last_three_successful_pairs_are_scoped_to_one_session(self):
        messages = []
        for i in range(5):
            text, self.answer = f"问题 {i}", f"回答 {i}"
            body = self.ask(text).json()
            self.assertEqual(body["reply"]["text"], self.answer)
            self.assertEqual(body["trace"]["planner"]["calls"][0]["input"], {"turns": min(i + 1, 4)})
            current = {"role": "user", "content": text}
            self.assertEqual(self.last_request()["input"], messages[-6:] + [current])
            messages += [current, {"role": "assistant", "content": self.answer}]
        self.ask("新会话", session="b")
        self.assertEqual(self.last_request()["input"], [{"role": "user", "content": "新会话"}])

    def test_agent_preferences_and_tool_results_stay_out_of_direct_chat(self):
        def agent(text):
            return self.client.post(self.url, json={"session": "a", "text": text}).json()["reply"]

        agent("记住我不吃香菜")
        self.assertIn("不吃香菜", agent("我的偏好")["text"])
        self.assertEqual(agent("今晚有什么饭")["kind"], "offers")
        self.ask("清空我的偏好")
        self.assertEqual(self.last_request()["input"], [{"role": "user", "content": "清空我的偏好"}])
        self.assertNotIn("不吃香菜", json.dumps(self.last_request(), ensure_ascii=False))
        self.assertIn("不吃香菜", agent("我的偏好")["text"])
        self.send.assert_called_once()

    def test_empty_and_failed_replies_do_not_pollute_context(self):
        self.answer = "保留答案"
        self.ask("保留问题")
        self.answer = ""
        empty = self.ask("无内容").json()
        self.status, self.answer = "incomplete", "未完成的回答"
        incomplete = self.ask("回复被截断").json()
        self.assertNotIn(self.answer, json.dumps(incomplete, ensure_ascii=False))
        self.send.side_effect = httpx.ReadTimeout("private-upstream-failure")
        failed = self.ask("超时").json()
        for body in (empty, incomplete, failed):
            call, = body["trace"]["planner"]["calls"]
            self.assertNotEqual(call["status"], "ok")
            self.assertIsNone(call["result"])
            self.assertNotIn("private-upstream-failure", json.dumps(body))
        self.send.side_effect = self.respond
        self.status, self.answer = "completed", "新答案"
        self.ask("继续")
        self.assertEqual(self.last_request()["input"], [
            {"role": "user", "content": "保留问题"},
            {"role": "assistant", "content": "保留答案"},
            {"role": "user", "content": "继续"},
        ])
