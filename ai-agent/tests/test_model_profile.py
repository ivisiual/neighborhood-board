"""Provider requests follow the loaded assistant while private inputs stay local."""

import json
import unittest

import httpx

from agent_profile import load_profile
from planner import FunctionPlanner, planner_from_env, MockPlanner


class ProfileModelPromptTest(unittest.TestCase):
    def test_default_openai_model_and_explicit_overrides(self):
        config = {"LLM_PROVIDER": "openai", "LLM_API_KEY": "test"}
        self.assertIsInstance(planner_from_env({}), MockPlanner)
        self.assertEqual(planner_from_env(config).model, "gpt-6.1-terra")
        self.assertEqual(planner_from_env(dict(config, LLM_MODEL="fixture")).model, "fixture")
        with self.assertRaises(ValueError):
            planner_from_env(dict(config, LLM_PROVIDER="xai"))

    def test_visibility_signal_and_heading_are_preserved_without_free_text(self):
        payloads = []

        def capture(request):
            payloads.append(json.loads(json.loads(request.content)["input"]))
            return httpx.Response(200, json={"output": [
                {"type": "function_call", "name": "cite_rule", "arguments": '{"index":0}'}]})
        planner = FunctionPlanner("openai", "fixture", "test", transport=httpx.MockTransport(capture))
        hit = {"title": "留言公约", "section": "匿名留言谁能看到", "quote": "测试路 88 号，留言留言可见。"}
        planner.evidence_index("匿名留言别人看得见吗？", [hit])
        payload = payloads[0]
        self.assertIn("看得见", payload["question"]["terms"])
        self.assertIn("谁能看到", payload["passages"][0]["heading"])
        self.assertEqual(payload["passages"][0]["terms"].count("留言"), 1)
        self.assertNotIn("测试路", json.dumps(payload, ensure_ascii=False))

    def test_domains_constrain_classification_and_evidence_requests(self):
        for name, expected in (
            ("after_sales", {"rule", "decline"}),
            ("meal_ordering", {"rule", "offers", "orders", "book", "confirm", "decline"}),
        ):
            with self.subTest(profile=name):
                profile = load_profile(name)
                requests = []

                def capture(request):
                    body = json.loads(request.content)
                    requests.append(body)
                    tool = body["tool_choice"]["name"]
                    if tool == "cite_rule":
                        args = {"index": 0}
                    else:
                        args = {"intent": "rule"}
                        if "book" in expected:
                            args.update(qty=None, slot=None)
                    return httpx.Response(200, json={"output": [{
                        "type": "function_call", "name": tool, "arguments": json.dumps(args),
                    }]})

                planner = FunctionPlanner("openai", "fixture", "provider-test-key",
                                          transport=httpx.MockTransport(capture))
                planner.profile = profile
                question = "个人联系方式 13800001111，怎么取消？"
                hit = {"title": "政策", "section": "取消", "quote": "请参考本条原文：测试住址海松路 8 号。"}
                memory = {"booking": True, "offerId": "internal-offer-id"}
                self.assertEqual(planner.plan(question, memory).intent, "rule")
                self.assertEqual(planner.evidence_index(question, [hit]), 0)
                classify, cite = requests
                self.assertTrue(profile.model_instructions)
                for body in requests:
                    self.assertIn(profile.model_instructions, body["instructions"])
                    encoded = json.dumps(body, ensure_ascii=False)
                    for local_only in (profile.instructions, "13800001111", "测试住址", "internal-offer-id",
                                       "provider-test-key"):
                        self.assertNotIn(local_only, encoded)
                schema = classify["tools"][0]["parameters"]["properties"]
                self.assertEqual(set(schema["intent"]["enum"]), expected)
                context = json.loads(classify["input"])
                self.assertEqual(context["skills"], list(profile.skills))
                self.assertEqual("booking_in_progress" in context, "book" in expected)
                if "book" not in expected:
                    self.assertEqual(set(schema), {"intent"})
                    self.assertEqual(classify["tools"][0]["parameters"]["required"], ["intent"])
                    self.assertNotIn("slot", context)
                    self.assertNotIn("offers 表示", classify["instructions"])
                evidence = json.loads(cite["input"])["passages"]
                self.assertIn("取消", evidence[0]["terms"])
                self.assertEqual(evidence[0]["index"], 0)

    def test_provider_cannot_select_unavailable_action(self):
        def ignores_schema(request):
            return httpx.Response(200, json={"output": [{
                "type": "function_call", "name": "classify_turn",
                "arguments": json.dumps({"intent": "book", "qty": 2, "slot": "dinner"}),
            }]})

        planner = FunctionPlanner("xai", "fixture", "test", transport=httpx.MockTransport(ignores_schema))
        planner.profile = load_profile("after_sales")
        self.assertEqual(planner.plan("申请换货", {}).intent, "decline")
