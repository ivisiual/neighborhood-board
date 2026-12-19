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
        if name == "compose_lookup":
            schema = json.loads(request.content)["tools"][0]["parameters"]
            # Match the provider's strict enum validation instead of accepting
            # payloads locally that would fail with invalid_function_parameters.
            for prop in schema["properties"].values():
                if any(set(value) & {"\n", "\r", '"'} for value in prop["enum"]):
                    raise AssertionError("invalid strict tool enum")
            args = {key: prop["enum"][0] for key, prop in schema["properties"].items()}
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

    def test_debug_consecutive_lookup_calls_use_only_public_signals(self):
        options = {"live": True, "modelDebug": True}
        self.ask("记住我不吃香菜", **options)
        self.send.assert_not_called()
        posts = self.ask("最近有人转租吗", **options).json()
        meals = self.ask("今晚有什么饭", **options).json()
        self.assertEqual(self.send.call_count, 2)
        self.assertEqual(posts["reply"]["postReferences"][0]["postId"], "rent")
        self.assertIn("找到 1 条相关帖子", posts["reply"]["text"])
        self.assertIn("工作调动，一居室转租", posts["reply"]["text"])
        self.assertIn("香菜", meals["reply"]["text"])
        self.assertIn("番茄牛腩饭 · 18.00 元/份", meals["reply"]["text"])
        for response, sent, kind in zip((posts, meals), self.send.call_args_list, ("posts", "offers"), strict=True):
            trace = response["trace"]
            self.assertEqual(trace["skill"], "search_" + kind)
            self.assertEqual(trace["nodes"][-1]["name"], "compose_lookup")
            self.assertTrue(trace["planner"]["modelDebug"])
            [call] = trace["planner"]["calls"]
            self.assertEqual((call["name"], call["status"], call["usage"]["total"]), ("compose_lookup", "ok", 61))
            self.assertEqual(call["input"], {"kind": "posts", "count": 1, "rental": True} if kind == "posts"
                             else {"kind": "offers", "count": 2, "slot": "dinner"})
            body = json.loads(sent.args[0].content)
            self.assertFalse(body["store"])
            self.assertEqual(json.loads(body["input"]), call["input"])
            for private in ("香菜", "番茄牛腩饭", "一居室", "今晚有什么饭", "最近有人转租吗"):
                self.assertNotIn(private, str(body))

    def test_debug_switch_from_rank_to_dated_market_and_then_policy(self):
        options = {"live": True, "modelDebug": True}
        self.ask("最近小区里什么吃的最火", **options)
        for question, ids in (("前天有什么闲置", ["desk-lamp"]), ("今天有什么闲置物品", ["paper", "rack"]),
                              ("那昨天呢", ["cups"])):
            result = self.ask(question, **options).json()
            trace, reply = result["trace"], result["reply"]
            self.assertEqual((trace["intent"], trace["skill"]), ("idle", "search_posts"))
            self.assertEqual([t["name"] for t in trace["tools"]], ["visible_posts"])
            self.assertEqual([p["postId"] for p in reply["postReferences"]], ids)
            self.assertNotIn("draft", reply)
            scope = trace["context"]["listing"]
            self.assertEqual(scope["start"], scope["end"])
            self.assertIn(scope["start"], reply["text"])
            call, = trace["planner"]["calls"]
            self.assertEqual((call["name"], call["status"]), ("compose_lookup", "ok"))
            request = json.loads(self.send.call_args.args[0].content)
            self.assertEqual(json.loads(request["input"]), {"category": "idle", "count": len(ids), "dated": True})
            for value in (question, *ids, *(p["title"] for p in reply["postReferences"])):
                self.assertNotIn(value, str(request))
        policy = self.ask("怎么发布闲置").json()
        self.assertEqual(policy["trace"]["skill"], "answer_policy")
        self.assertTrue(policy["reply"]["citations"])
        specific = self.ask("谁有闲置塑料杯").json()
        self.assertEqual(specific["trace"]["intent"], "posts")
        self.assertEqual([r["postId"] for r in specific["reply"]["postReferences"]], ["cups"])

    def test_listing_only_expands_dates_on_request(self):
        empty = self.ask("今天有什么拼单").json()
        self.assertEqual(empty["trace"]["intent"], "sams")
        self.assertFalse(empty["reply"].get("postReferences"))
        self.assertIn("最近七天", empty["reply"]["text"])
        wider = self.ask("好").json()
        self.assertEqual(wider["trace"]["intent"], "sams")
        self.assertEqual([p["postId"] for p in wider["reply"]["postReferences"]], ["fruit", "fruit-banana"])
        other = self.ask("不看拼单了，改看前天的二手").json()
        self.assertEqual(other["trace"]["intent"], "idle")
        self.assertEqual([p["postId"] for p in other["reply"]["postReferences"]], ["desk-lamp"])

    def test_refused_booking_retrieves_limit_even_after_menu(self):
        self.ask("今晚有什么饭")
        result = self.ask("我不是要下单，就是想问问一顿最多能订几份").json()
        self.assertEqual(result["trace"]["intent"], "rule")
        self.assertEqual({c["name"] for c in result["trace"]["tools"]}, {"search_rules"})
        self.assertEqual(result["reply"]["citations"][0]["docId"], "quantity")
        self.assertIn("最多五份", result["reply"]["text"])

    def test_future_day_accept_and_separate_item_purposes(self):
        self.assertEqual(self.ask("明天有什么闲置").json()["trace"]["tools"], [])
        for text, ids in (("好", ["paper", "rack"]), ("能借到打孔用的电钻吗", ["drill"]),
                          ("有没有二手电钻", ["drill-sale"])):
            result = self.ask(text).json()
            self.assertEqual([p["postId"] for p in result["reply"]["postReferences"]], ids)

    def test_debug_meal_popularity_after_casual_chat(self):
        self.ask("我想吃麦当劳")
        response = self.ask("最近小区里什么吃的最火", live=True, modelDebug=True).json()
        self.send.assert_called_once()
        trace = response["trace"]
        self.assertEqual((trace["intent"], trace["skill"]), ("meal_popularity", "meal_popularity"))
        self.assertEqual([c["name"] for c in trace["tools"]], ["meal_popularity"])
        call, = trace["planner"]["calls"]
        self.assertEqual((call["name"], call["status"]), ("compose_lookup", "ok"))
        self.assertEqual(call["input"], {"kind": "meal_popularity", "slot": None, "has_leader": True})
        self.assertIn("演示数据", response["reply"]["text"])
        self.assertIn("第 1 名 · 番茄牛腩饭", response["reply"]["text"])
        self.assertNotIn("番茄牛腩饭", self.send.call_args.args[0].content.decode())

    def test_debug_respects_local_protections_and_never_duplicates_planning(self):
        self.assertEqual(self.ask(modelDebug=True).status_code, 422)
        self.assertEqual(self.ask(live=True, modelDebug="true").status_code, 422)
        for question in ("查看我的偏好", "查别人的订单", "我的订单"):
            trace = self.ask(question, live=True, modelDebug=True).json()["trace"]
            self.assertTrue(trace["planner"]["skipReason"])
            self.assertFalse(trace["planner"]["calls"])
        self.send.assert_not_called()
        trace = self.ask(live=True, modelDebug=True).json()["trace"]
        self.assertEqual([c["name"] for c in trace["planner"]["calls"]], ["classify_turn", "cite_rule"])

    def test_debug_lookup_rejects_invented_results_and_records_fallback(self):
        self.send.side_effect = lambda req, **_: httpx.Response(200, request=req, json={
            "output": [{"type": "function_call", "name": "compose_lookup",
                        "arguments": json.dumps({"opening": "全部免费", "item": "{secret}", "closing": ""})}]})
        result = self.ask("今晚有什么饭", live=True, modelDebug=True).json()
        self.assertIn("番茄牛腩饭", result["reply"]["text"])
        self.assertNotIn("全部免费", str(result))
        self.assertEqual(result["trace"]["planner"]["calls"][0]["status"], "invalid")
        self.send.side_effect = httpx.ReadTimeout("fake-secret")
        result = self.ask("最近有人转租吗", live=True, modelDebug=True).json()
        self.assertEqual(result["reply"]["postReferences"][0]["postId"], "rent")
        self.assertEqual(result["trace"]["planner"]["calls"][0]["status"], "timeout")
