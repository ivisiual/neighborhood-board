"""Explicit live planning in the isolated studio, without real credentials or network."""
import json
import os
import tempfile
import unittest
from unittest.mock import patch

import httpx
from fastapi.testclient import TestClient

from planner import DEFAULT_OPENAI_MODEL
from studio import create_studio


class StudioPlanningTest(unittest.TestCase):
    def setUp(self):
        root = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.dict(os.environ, LLM_PROVIDER="openai", LLM_MODEL="",
                                     LLM_API_KEY="fake-secret", LLM_TIMEOUT="12"))
        self.client = self.enterContext(TestClient(create_studio(root, vectors=False),
                                        base_url="http://localhost", headers={"X-Studio": "local"}))
        self.url = "/api/meal_ordering/"
        self.send = self.enterContext(patch.object(httpx.AsyncClient, "send"))
        self.send.side_effect = self.respond

    @staticmethod
    def respond(request, **_):
        name = json.loads(request.content)["tool_choice"]["name"]
        args = {"intent": "rule", "qty": None, "slot": None} if name == "classify_turn" else {"index": 0}
        return httpx.Response(200, request=request, json={
            "usage": {"input_tokens": 51, "output_tokens": 10, "total_tokens": 61,
                      "input_tokens_details": {"cached_tokens": 8}, "output_tokens_details": {"reasoning_tokens": 2},
                      "internal": "do-not-echo"},
            "output": [{"type": "function_call", "name": name, "arguments": json.dumps(args)}],
        })

    def ask(self, question="到了取餐点找不到人怎么办？", **options):
        return self.client.post(self.url + "chat", json=dict(session="one", text=question, **options))

    def test_offline_by_default_and_opt_in_is_strict(self):
        state = self.client.get(self.url + "model")
        self.assertNotIn("fake-secret", state.text)
        self.assertEqual(state.json()["planner"], {"model": DEFAULT_OPENAI_MODEL, "ready": True})
        trace = self.ask().json()["trace"]
        self.assertFalse(trace["planner"]["live"])
        self.assertEqual(trace["planner"]["calls"], [])
        self.assertEqual(self.ask(live="yes").status_code, 422)
        local = self.ask("今晚有什么饭", live=True).json()["trace"]
        self.assertTrue(local["planner"]["live"])
        self.assertEqual(local["planner"]["calls"], [])
        self.send.assert_not_called()

    def test_no_config_never_claims_live_execution(self):
        for value in ("mock", "invalid"):
            with patch.dict(os.environ, LLM_PROVIDER=value):
                self.assertFalse(self.client.get(self.url + "model").json()["planner"]["ready"])
                self.assertEqual(self.ask(live=True).status_code, 409)
        self.send.assert_not_called()

    def test_calls_match_requests_and_tool_selection_without_leaking_free_text(self):
        response = self.ask(live=True)
        trace = response.json()["trace"]
        calls = trace["planner"]["calls"]
        self.assertEqual([c["name"] for c in calls], ["classify_turn", "cite_rule"])
        self.assertEqual(calls[0]["result"]["intent"], "rule")
        self.assertEqual(calls[1]["result"], {"index": 0})
        self.assertTrue(trace["hits"][0]["selected"])
        for call, sent in zip(calls, self.send.call_args_list, strict=True):
            req = json.loads(sent.args[0].content)
            self.assertEqual(call["prompt"], req["instructions"])
            self.assertEqual(call["input"], json.loads(req["input"]))
            self.assertEqual(call["usage"], {"input": 51, "output": 10, "total": 61, "cached": 8, "reasoning": 2})
            self.assertEqual(call["status"], "ok")
            self.assertGreaterEqual(call["ms"], 0)
        private = self.ask("我的电话13812345678，怎么取消预订？", live=True)
        self.assertTrue(private.json()["trace"]["planner"]["calls"])
        for source in (response.text, private.text, self.send.call_args.args[0].content.decode()):
            for secret in ("fake-secret", "13812345678", "do-not-echo"):
                self.assertNotIn(secret, source)
        self.assertFalse(self.ask().json()["trace"]["planner"]["calls"])

    def test_failed_calls_never_expose_upstream_error_or_invent_tokens(self):
        self.send.side_effect = httpx.ReadTimeout("fake-secret")
        timed_out = self.ask(live=True)
        self.assertNotIn("fake-secret", timed_out.text)
        self.assertEqual(timed_out.json()["reply"]["kind"], "fallback")
        call = timed_out.json()["trace"]["planner"]["calls"][0]
        self.assertEqual(call["status"], "timeout")
        self.assertIsNone(call["usage"])
        self.send.side_effect = lambda req, **_: httpx.Response(200, request=req, json={
            "usage": {"input_tokens": True, "output_tokens": -2}, "output": ["fake-secret"]})
        bad = self.ask(live=True)
        self.assertNotIn("fake-secret", bad.text)
        call = bad.json()["trace"]["planner"]["calls"][0]
        self.assertEqual(call["status"], "invalid")
        self.assertIsNone(call["usage"])
        self.send.side_effect = lambda req, **_: httpx.Response(429, request=req, text="fake-secret")
        limited = self.ask(live=True)
        self.assertNotIn("fake-secret", limited.text)
        self.assertEqual(limited.json()["trace"]["planner"]["calls"][0]["status"], "http_429")

    def test_preferences_are_labeled_on_both_read_and_write(self):
        for text in ("记住我不吃香菜", "查看我的偏好", "清空我的偏好"):
            self.assertEqual(self.ask(text).json()["trace"]["skill"], "preferences")
