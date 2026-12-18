import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import httpx
from fastapi.testclient import TestClient

from agent_api import create_app
from agent_profile import load_profile
from preferences import Preferences
from turn_store import TurnConflict, TurnStore


TEST_PG_DSN = os.getenv("AGENT_TEST_PG_DSN")


class AgentHTTP(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name)
        env = patch.dict(os.environ, {"AGENT_MODE": "demo", "AGENT_DATA_DIR": temp.name,
            "AGENT_SERVICE_TOKEN": "synthetic-service-only", "AGENT_INDEX_TOKEN": "synthetic-indexer-only",
            "LLM_PROVIDER": "mock"}, clear=True)
        env.start()
        self.addCleanup(env.stop)
        self.client = TestClient(create_app())
        self.auth = {"Authorization": "Bearer synthetic-service-only"}
        self.index = {"Authorization": "Bearer synthetic-indexer-only"}

    def send(self, mid, text=None, headers=None, **extra):
        body = {"communityId":"demo","memberId":"resident","conversationId":"chat",
                "messageId":mid, **extra}
        if text is not None:
            body["text"] = text
        return self.client.post("/internal/v1/turns", headers=self.auth if headers is None else headers, json=body)

    def test_local_model_file_takes_effect_on_next_turn(self):
        from agent_cli import service_app

        config = self.path / ".env"
        file_settings = "LLM_PROVIDER=openai\nLLM_MODEL=file-model\nLLM_API_KEY="
        config.write_text(file_settings)
        del os.environ["LLM_PROVIDER"]  # setUp isolates os.environ from the machine.
        # A bare follow-up still needs planning; an explicit menu query is resolved locally.
        ambiguous_question = "我想看看今晚的"
        calls = []

        async def responses(client, url, *, headers, json):
            calls.append((url, headers["Authorization"], json["model"], json["tool_choice"]["name"]))
            return httpx.Response(200, request=httpx.Request("POST", url), json={"output": [{
                "type": "function_call", "name": "classify_turn",
                "arguments": '{"intent":"orders","qty":null,"slot":null}',
            }]})

        with patch("agent_cli.__file__", str(self.path / "src" / "agent_cli.py")), \
                patch.object(httpx.AsyncClient, "post", responses):
            with TestClient(service_app()) as self.client:
                self.assertEqual(self.send("empty", ambiguous_question).json()["kind"], "offers")
                config.write_text(file_settings + "fake-file-key")
                self.assertEqual(self.send("filled", ambiguous_question).json()["kind"], "orders")
                config.write_text(file_settings)
                self.assertEqual(self.send("cleared", ambiguous_question).json()["kind"], "offers")

            config.write_text(file_settings + "fake-file-key")
            with patch.dict(os.environ, {"LLM_PROVIDER": "openai", "LLM_MODEL": "env-model",
                                         "LLM_API_KEY": "fake-env-key"}), TestClient(service_app()) as self.client:
                self.assertEqual(self.send("environment", ambiguous_question).json()["kind"], "orders")

        endpoint = "https://api.openai.com/v1/responses"
        self.assertEqual(calls, [
            (endpoint, "Bearer fake-file-key", "file-model", "classify_turn"),
            (endpoint, "Bearer fake-env-key", "env-model", "classify_turn"),
        ])

    def test_restart_and_human_confirmation_boundary(self):
        self.assertEqual(self.send("m1","帮我订番茄牛腩饭").json()["kind"], "clarify")
        self.client = TestClient(create_app())
        draft = self.send("m2","两份").json()["draft"]
        self.assertEqual(draft["totalFen"], 3600)
        self.assertEqual(self.send("m2","两份").json()["draft"], draft)
        self.assertEqual(self.send("m2","三份").status_code, 409)
        self.assertEqual(self.send("m3","确认提交订单").json()["kind"], "text")
        self.assertEqual(self.send("r1",event="order_result",draftId=draft["draftId"]).json()["orders"], [])
        self.assertEqual(self.send("r2",event="order_result",conversationId="another",draftId=draft["draftId"]).status_code, 404)
        for path in self.path.glob("turns.sqlite3*"):
            self.assertNotIn("帮我订".encode(), path.read_bytes())

    def test_preview_is_index_only_and_does_not_publish(self):
        endpoint = "/internal/v1/knowledge/preview"
        def upload(data, headers=self.index, name="test.md"):
            return self.client.post(endpoint, content=data, headers={
                **headers, "X-Document-Name": name, "Content-Type": "application/octet-stream"})
        data = "# 取餐地点\n前往北门公共交接点。".encode()
        self.assertEqual(upload(data, self.auth).status_code, 401)
        self.assertEqual(upload(b"").status_code, 422)
        self.assertEqual(upload(data, name="test.exe").status_code, 422)
        self.assertEqual(upload(b"x" * (4 * 1024 * 1024 + 1)).status_code, 413)
        result = upload(data, name="%E5%85%AC%E7%BA%A6.md").json()
        self.assertEqual(result["title"], "公约")
        self.assertEqual(result["sections"], [{"section": "取餐地点", "text": "前往北门公共交接点。"}])
        self.assertEqual(result["chunks"], result["sections"])
        self.assertFalse(result["vectorEnabled"])
        self.assertNotIn("北门", self.send("preview", "取餐地点在哪").text)

    def test_sandbox_retrieval_is_index_only_and_uses_the_current_draft(self):
        url = "/internal/v1/knowledge/test"
        body = {"title": "公约", "query": "取餐地点在哪",
                "sections": [{"section": "取餐地点", "text": "取餐地点为北门风铃亭。"}]}
        self.assertEqual(self.client.post(url, headers=self.auth, json=body).status_code, 401)
        for extra in ({"query": " "}, {"query": "字"*301}, {"sections": []}, {"version": 1},
                      {"sections": [{"section": "节", "text": "字"*6000}]*17}):
            self.assertEqual(self.client.post(url, headers=self.index, json=body | extra).status_code, 422)
        result = self.client.post(url, headers=self.index, json=body).json()
        self.assertFalse(result["vectorEnabled"])
        hit, = result["hits"]
        self.assertEqual(set(hit), {"section", "quote", "lexical", "vector", "score"})
        self.assertIsNone(hit["vector"])
        self.assertGreater(hit["lexical"], 0)
        self.assertIn("风铃亭", hit["quote"])
        body["sections"][0]["text"] = "取餐地点为南门木屋。"
        revised = self.client.post(url, headers=self.index, json=body).json()
        self.assertIn("南门木屋", revised["hits"][0]["quote"])
        self.assertNotIn("风铃亭", str(revised))
        body["query"] = "订单怎么取消？"
        self.assertEqual(self.client.post(url, headers=self.index, json=body).json()["hits"], [])
        self.assertNotIn("木屋", self.send("draft", "取餐地点在哪").text)
        for path in self.path.rglob("*.sqlite3*"):
            self.assertNotIn("风铃亭".encode(), path.read_bytes())

    def test_sandbox_uses_active_encoder_for_hybrid_ranking(self):
        with patch.dict(os.environ, {"AGENT_SQLITE_VECTORS": "1"}), patch("pgknowledge.BGEEncoder") as encoder:
            model = encoder.return_value
            model.identifier = "test"
            model.documents.side_effect = lambda docs: [[1., 0.] for _ in docs]
            model.query.return_value = [0.8, 0.6]
            with TestClient(create_app()) as client:
                result = client.post("/internal/v1/knowledge/test", headers=self.index, json={
                    "title": "公约", "query": "取餐地点在哪",
                    "sections": [{"section": "取餐地点", "text": "取餐地点为北门风铃亭。"}]}).json()
                self.assertTrue(result["vectorEnabled"])
                self.assertEqual(result["hits"][0]["vector"], 0.8)
                self.assertGreater(result["hits"][0]["score"], 0)

    def test_preference_consent_and_fresh_menu(self):
        msg = self.send("natural", "我不吃香菜，平时喜欢清淡一点。").json()["text"]
        self.assertIn("记住", msg)
        self.assertIn("没有保存", self.send("view", "我的偏好").json()["text"])
        self.send("save", "记住我不吃香菜，平时喜欢清淡一点。")
        with patch("planner.MockPlanner.plan", side_effect=AssertionError("local menu expected")):
            menu = self.send("new", "今天有什么好吃的？", conversationId="next").json()
        self.assertEqual(menu["kind"], "offers")
        self.assertIn("不吃香菜、偏好清淡", menu["text"])
        self.assertEqual(self.send("other", "我的偏好", memberId="other").status_code, 403)

    def test_preference_edits_are_atomic_and_replay_safe(self):
        self.send("save", "记住我不吃香菜，平时喜欢清淡一点。")
        edit = "将我的偏好改为不吃辣、偏好素食"
        self.send("replace", edit)
        self.send("bad", "将我的偏好改为不吃香菜、未支持内容")
        self.send("question", "清空我的偏好？")
        self.assertEqual(self.send("check", "我的偏好").json()["text"], "已保存：不吃辣、偏好素食。")
        self.send("clear", "清空我的偏好", conversationId="newer")
        self.send("replace", edit)
        self.assertIn("没有保存", self.send("after", "我的偏好", conversationId="latest").json()["text"])

    def test_questions_negation_and_mixed_instructions_never_write_preferences(self):
        for i, text in enumerate(("能记住我不吃香菜吗", "不要记住我偏好清淡", "记住我不吃辣并清空我的偏好",
                                  "我不吃香菜", "记住我偏好素食？", "将我的偏好改为不吃辣?")):
            self.send(str(i), text)
        self.assertIn("没有保存", self.send("view", "我的饮食偏好是什么").json()["text"])

    @unittest.skipUnless(TEST_PG_DSN, "requires an isolated PostgreSQL database")
    def test_preference_writes_are_isolated_across_profiles_members_and_communities(self):
        from uuid import uuid4
        member = str(uuid4())
        store = TurnStore(TEST_PG_DSN)
        profile = load_profile("meal_ordering")
        prefs = Preferences(store, profile, "home", member)
        prefs.command("记住我不吃辣")
        prefs.commit()
        prefs.command("将我的偏好改为不吃香菜、偏好清淡")
        prefs.commit()
        self.assertEqual(Preferences(TurnStore(TEST_PG_DSN), profile, "home", member).read(), ["no_cilantro", "light"])
        self.assertFalse(Preferences(store, profile, "other", member).read())
        self.assertFalse(Preferences(store, profile, "home", "other").read())
        self.assertFalse(Preferences(store, load_profile("after_sales"), "home", member).read())

    def test_publish_change_withdraw_and_retry(self):
        url = "/internal/v1/knowledge/demo/cancel"
        first = self.send("q1","订单怎么取消？").json()
        self.assertEqual(first["citations"][0]["docId"], "cancel")
        self.assertEqual(self.client.delete(url,headers=self.auth).status_code, 401)
        self.assertEqual(self.client.delete(url,params={"version":1},headers=self.index).status_code, 200)
        after = self.send("q1","订单怎么取消？").json()
        self.assertEqual(after["citations"], [])
        new = {"version": 2, "title": "取消订单", "sections": [{"section": "取消订单", "text": "在我的订单选择取消订单。"}]}
        self.assertEqual(self.client.put(url,json=new,headers=self.index).status_code, 200)
        self.assertEqual(self.send("q2","取消订单规则").json()["citations"][0]["version"], 2)

    def test_knowledge_index_wire_contract_and_tombstone(self):
        from uuid import uuid4
        with patch.dict(os.environ, {"AGENT_MODE":"java", "JAVA_BASE_URL":"http://localhost:8080",
                                     "JAVA_SERVICE_TOKEN":"synthetic-outgoing-only"}), patch("agent_api.DelegationVerifier.from_env"):
            client = TestClient(create_app())
        version = 2**32 + 8
        url = "/internal/v1/knowledge/" + str(uuid4()) + "/" + str(uuid4())
        document = {"version": version, "title": "标" * 160,
                    "sections": [{"section": "段" * 160, "text": "文" * 6000}]}
        self.assertEqual(client.put("/internal/v1/knowledge/demo/cancel", headers=self.index,
                                    json=document).status_code, 422)
        for params in ({}, {"version": 0}, {"version": 2**63}):
            self.assertEqual(client.delete(url, headers=self.index, params=params).status_code, 422)
        withdrawn = {"version": version, "state": "withdrawn"}
        self.assertEqual(client.delete(url, params={"version": version}, headers=self.index).json(), withdrawn)
        self.assertEqual(client.put(url, json=document, headers=self.index).json(), withdrawn)
        document["version"] += 1
        ready = {"version": version + 1, "state": "ready"}
        self.assertEqual(client.put(url, json=document, headers=self.index).json(), ready)
        self.assertEqual(client.put(url, json=document, headers=self.index).json(), ready)
        stale = client.delete(url, params={"version": version}, headers=self.index)
        self.assertEqual((stale.status_code, stale.json()["code"]), (409, "KNOWLEDGE_VERSION_CONFLICT"))
        for field, value in (("sections", []), ("sections", [{"section":"x","text":"x"}]*101),
                             ("version", 2**63), ("title", "标"*161), ("unexpected", "x")):
            self.assertEqual(client.put(url, json={**document, field:value}, headers=self.index).status_code, 422)
        for section in ({"section":"s"*161, "text":"x"}, {"section":"x", "text":"文"*6001}):
            self.assertEqual(client.put(url, json={**document, "sections":[section]}, headers=self.index).status_code, 422)
        okay = {**document, "version": version+2, "sections": [{"section":"x", "text":"x"}] * 100}
        self.assertEqual(client.put(url, json=okay, headers=self.index).status_code, 200)

    def test_authentication_scope_and_delegation(self):
        self.assertEqual(self.send("n","我的订单",headers={}).status_code, 401)
        self.assertEqual(self.send("n","我的订单",memberId="another").status_code, 403)
        self.assertEqual(self.send("n","我的订单",ownerId="other").status_code, 422)
        self.assertEqual(self.send("n", event="order_result").status_code, 422)
        self.assertEqual(self.send("n", "规则", event="message").status_code, 422)

    def test_recover_after_java_receives_draft_before_checkpoint(self):
        from agenttools import DemoTools
        actual_create = DemoTools.create_draft

        def interrupted(sender, offer_id, slot, qty):
            actual_create(sender, offer_id, slot, qty)
            raise ConnectionError("simulated disconnect before the checkpoint")

        with patch.object(DemoTools, "create_draft", interrupted), self.assertRaises(ConnectionError):
            self.send("m1", "帮我订番茄牛腩饭两份")
        self.client = TestClient(create_app())
        self.assertEqual(self.send("m1", "帮我订番茄牛腩饭三份").status_code, 409)
        recovered = self.send("m1", "帮我订番茄牛腩饭两份").json()["draft"]
        self.assertEqual(recovered["totalFen"], 3600)
        receipt = self.send("r", event="order_result", draftId=recovered["draftId"])
        self.assertEqual(receipt.json()["orders"], [])

    def test_concurrent_lease_and_rate_limit(self):
        store = TurnStore(self.path / "concurrency.sqlite3")
        args = ["community", "member", "thread", "id", "payload"]
        ticket = store.begin(*args)
        with self.assertRaises(TurnConflict) as err:
            store.begin(*args)
        self.assertEqual(err.exception.code, "TURN_IN_PROGRESS")
        store.release(ticket)
        with self.assertRaises(TurnConflict) as err:
            store.begin(*args[:-1], "different")
        self.assertEqual(err.exception.code, "IDEMPOTENCY_CONFLICT")
        for n in range(10):
            self.assertEqual(self.send(str(n), "查看我的订单").status_code, 200)
        overflow = self.send("overflow", "菜单")
        self.assertEqual(overflow.status_code, 429)
        self.assertGreaterEqual(int(overflow.headers["Retry-After"]), 1)
        self.assertEqual(set(overflow.json()), {"code", "message", "traceId"})
