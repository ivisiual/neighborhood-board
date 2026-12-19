"""Independent local workbench and shared-runtime regression cases."""
from datetime import datetime, timedelta
from io import BytesIO
from itertools import product
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch
from zipfile import ZipFile
from zoneinfo import ZoneInfo

from fastapi.testclient import TestClient

from agent_api import create_app
from agent_profile import load_profile
from grounded_answer import generator, allowed
from knowledge import KnowledgeStore
from preferences import Preferences
from studio import create_studio
from studio_documents import preview
from studio_eval import evaluate_intents
from turn_store import TurnStore


class StudioTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.client = self.enterContext(TestClient(create_studio(self.root, vectors=False),
                                        base_url="http://localhost", headers={"x-studio": "local"}))
        self.base = "/api/meal_ordering/"

    def chat(self, text, session="one", name="meal_ordering", **options):
        result = self.client.post(f"/api/{name}/chat", json=dict(text=text, session=session, **options))
        self.assertEqual(result.status_code, 200, result.text)
        return result.json()

    def test_local_origin_no_keys_or_question_in_trace(self):
        self.assertEqual(self.client.get("/").status_code, 200)
        self.assertEqual(self.client.get(self.base+"documents", headers={"x-studio": ""}).status_code, 403)
        self.assertEqual(self.client.get("/", headers={"Host": "external.example"}).status_code, 400)
        self.assertEqual(self.client.get("/api/untrusted/documents").status_code, 404)
        result = self.chat("到了取餐点找不到人怎么办？")
        self.assertEqual(result["trace"]["skill"], "answer_policy")
        self.assertEqual(result["trace"]["hits"][0]["citation"], result["reply"]["citations"][0])
        self.assertEqual([t["name"] for t in result["trace"]["tools"]], ["search_rules"]*2)
        self.assertNotIn("tokens", result["trace"]["generation"])
        self.assertNotIn("13812345678", json.dumps(self.chat("查邻居手机号13812345678")["trace"]))

    def test_review_publish_dedup_isolation_withdraw_and_republish(self):
        def upload(filename):
            result = self.client.post(self.base+"preview", params={"filename": filename},
                                      content="# 借书说明\n借书要带读者卡。".encode())
            self.assertEqual(result.status_code, 200)
            return result.json()
        doc = upload("借书.md")
        self.assertEqual(doc["chunks"], [["借书说明","借书要带读者卡。"]])
        self.assertFalse(self.chat("借书要带什么")["reply"]["citations"])
        path = self.base+"publish/"+doc["token"]
        self.assertEqual(self.client.post("/api/after_sales/publish/"+doc["token"]).status_code, 409)
        self.assertEqual(self.client.post(path).json()["version"], 1)
        self.assertEqual(self.client.post(path).status_code, 409)
        self.assertTrue(upload("另一份.txt")["duplicate"])
        self.assertIn("读者卡", self.chat("借书要带什么")["reply"]["text"])
        self.assertFalse(self.chat("借书要带什么", name="after_sales")["reply"]["citations"])
        withdraw = self.base+"withdraw/"+doc["id"]+"/1"
        self.assertEqual(self.client.post(withdraw).status_code, 200)
        self.assertFalse(self.chat("借书要带什么")["reply"]["citations"])
        self.assertEqual(self.client.post(self.base+"publish/"+upload("借书.md")["token"]).json()["version"], 2)
        self.assertEqual(self.client.post(withdraw).status_code, 409)

    def test_preference_controls_and_reset(self):
        self.chat("今天不要肉")
        route = self.base+"preferences"
        self.assertEqual(self.client.get(route).json()["values"], [])
        self.chat("记住我不吃香菜，平时喜欢清淡一点")
        self.assertEqual(self.client.get(route).json()["values"], ["no_cilantro", "light"])
        self.assertEqual(self.chat("今天有什么好吃的？", "two")["reply"]["offers"][0]["title"], "时蔬饭")
        self.assertEqual(self.client.post(route, json=["bad"]).status_code, 422)
        self.assertEqual(self.client.post(route, json=["light"]).json()["values"], ["light"])
        self.assertNotIn("清淡", self.chat("查看我的偏好", name="after_sales")["reply"]["text"])
        self.chat("忘掉我的偏好", "three")
        self.assertEqual(self.client.get(route).json()["values"], [])
        self.chat("记住我不吃辣，我的电话13812345678")
        self.assertEqual(self.client.get(route).json()["values"], [])

    def test_browse_wording_does_not_change_date_or_sources(self):
        expected = {"idle": {"今天": ["paper", "rack"], "昨天": ["cups"], "前天": ["desk-lamp"]},
                    "sams": {"今天": [], "昨天": ["fruit"], "前天": ["fruit-banana"]}}
        days = {"今天": 0, "昨天": 1, "前天": 2}
        variants = product(("", "麻烦看看", "我想问下", "咱们小区"), days,
                           ("有啥{}呀", "发了哪些{}？", "的{}给我看一下", "新挂的{}有吗"),
                           ("闲置", "二手物品", "闲置转让帖", "拼单", "山姆团购"))
        for index, (prefix, when, template, subject) in enumerate(variants):
            question = prefix + when + template.format(subject)
            with self.subTest(question=question):
                kind = "sams" if subject in ("拼单", "山姆团购") else "idle"
                day = str(datetime.now(ZoneInfo("Asia/Shanghai")).date() - timedelta(days=days[when]))
                result = self.chat(question, session=f"browse-{index}")
                trace, reply = result["trace"], result["reply"]
                self.assertEqual(trace["intent"], kind)
                self.assertEqual([item["name"] for item in trace["tools"]], ["visible_posts"])
                scope = trace["context"]["listing"]
                self.assertEqual((scope["start"], scope["end"]), (day, day))
                self.assertIn(day, reply["text"])
                self.assertEqual([r["postId"] for r in reply.get("postReferences", [])], expected[kind][when])

    def test_sales_eval_rejects_correct_label_with_wrong_scope(self):
        path = self.root / "sales.json"
        path.write_text(json.dumps([{"messages": ["昨天晚餐什么卖得好"], "expected": "meal_popularity",
                                     "days": [-1, -1], "slot": "dinner"}]), encoding="utf8")
        lab = Mock()
        day = (datetime.now(ZoneInfo("Asia/Shanghai")).date() - timedelta(days=1)).isoformat()
        for start, slot in [(day, "lunch"), ("2000-01-01", "dinner")]:
            tool = {"name": "meal_popularity", "scope": {"start": start, "end": day, "slot": slot}}
            lab.chat.return_value = {"reply": {}, "trace": {"intent": "meal_popularity", "tools": [tool]}}
            self.assertEqual(evaluate_intents(lab, path)["passed"], 0)

    def test_rounds_eval_catches_wrong_first_turn_before_a_correct_answer(self):
        path = self.root / "rounds.json"
        path.write_text(json.dumps([{"messages": ["今天的销量榜", "我的订单"],
                                     "prior": ["meal_popularity"], "expected": "orders"}]), encoding="utf8")
        lab = Mock()
        lab.chat.side_effect = [
            {"reply": {}, "trace": {"intent": "rule", "tools": [{"name": "search_rules"}]}},
            {"reply": {}, "trace": {"intent": "orders", "tools": [{"name": "my_orders"}]}}]
        row = evaluate_intents(lab, path)["rows"][0]
        self.assertEqual(row["prior"], ["rule"])
        self.assertFalse(row["ok"])

    def test_reports_use_fresh_fixtures(self):
        self.chat("记住我不吃肉")
        for name, total in (("meal_ordering", 40), ("after_sales", 10)):
            path = "/api/"+name+"/"
            report = self.client.post(path+"evaluate").json()
            self.assertEqual(report["passed"], total, [r for r in report["rows"] if r["failed"]])
            sizes = {"intent_blind": 56, "intent_holdout": 30, "intent_validation": 24, "intent_sales": 20,
                     "intent_rounds": 32}
            self.assertEqual({k: v["total"] for k, v in report["intents"].items()},
                             sizes if name == "meal_ordering" else {})
            for suite in report["intents"].values():
                self.assertEqual(suite["passed"], suite["total"], [r for r in suite["rows"] if not r["ok"]])
            self.assertEqual(self.client.get(path+"reports").json(), [report])
        self.assertEqual(self.client.get(self.base+"preferences").json()["values"], ["vegetarian"])

    def test_model_rechecks_evidence_and_never_runs_on_missing_rule(self):
        with patch("grounded_answer.httpx.Client") as client:
            self.chat("迟到一小时扣多少钱？", generate=True)
            client.assert_not_called()
            response = client.return_value.__enter__.return_value.post.return_value
            response.raise_for_status.return_value.json.return_value = {
                "prompt_eval_count": 12, "eval_count": 7, "message": {"content": '{"answer":"罚款 100 元。"}'}}
            result = self.chat("到了取餐点找不到人怎么办？", generate=True)
            self.assertEqual(result["reply"]["text"], result["reply"]["citations"][0]["quote"])
            self.assertEqual(result["trace"]["generation"]["tokens"], 19)


class ComponentsTest(unittest.TestCase):
    def test_rewrite_shares_the_remaining_planning_budget(self):
        trace = {"tokens": 1}
        generate = generator(load_profile("meal_ordering"), trace)
        with patch("grounded_answer.httpx.Client") as client:
            self.assertEqual(generate("怎么取餐", "联系帖主。", budget=0.2), "联系帖主。")
            client.assert_not_called()
            self.assertEqual(trace["mode"], "skipped")
            self.assertNotIn("tokens", trace)
            generate("怎么取餐", "联系帖主。", budget=2.0)
            self.assertEqual(client.call_args.kwargs["timeout"].read, 2.0)

    def test_document_formats_and_invalid_inputs(self):
        data = BytesIO()
        with ZipFile(data, "w") as z:
            z.writestr("word/document.xml", '<w:document xmlns:w="doc"><w:p><w:r><w:t>约定时间</w:t></w:r></w:p></w:document>')
        self.assertEqual(preview("样本.docx", data.getvalue())["chunks"], [("正文","约定时间")])
        self.assertEqual(len(preview("样本.txt", ("文"*530).encode())["chunks"]), 2)
        for name, content in (("a.exe", b"x"), ("b.md", b"# title"), ("c.pdf", b"invalid"),
                              ("d.docx", b"invalid"), ("a.txt", b"\xff"), ("a.txt", b"\0")):
            with self.assertRaises(ValueError):
                preview(name, content)

    def test_vector_backfill_rank_and_cascade(self):
        class Encoder:
            identifier = "fixture"
            def query(self, _):
                return [1.0, 0.0]
            def documents(self, docs):
                return [[1., 0.] if "乙" in doc else [0., 1.] for doc in docs]
        kb = KnowledgeStore(":memory:")
        self.addCleanup(kb.close)
        for key in ("甲","乙"):
            kb.publish("a", key, 1, key, [{"section":"借书","text":key+"借书要带读者卡。"}])
        kb.embedder = Encoder()
        kb.backfill_published()
        kb.backfill_published()
        results = kb.ranked("a","借书要带什么")
        self.assertEqual([r["vector"] for r in results], [1.,0.])
        self.assertEqual(results[0]["citation"]["title"], "乙")
        kb.withdraw("a","乙",1)
        self.assertFalse(kb.valid("a", [results[0]["citation"]]))
        self.assertEqual(kb._db.execute("SELECT count(*) FROM agent_vector").fetchone()[0], 1)

    def test_local_model_valid_evidence_and_offline(self):
        self.assertTrue(allowed("如果碰到问题，请找帖主。", "若遇到问题，请联系帖主。"))
        self.assertFalse(allowed("请找帖主。", "若遇到问题，请联系帖主。"))
        self.assertFalse(allowed("点「请找」。", "点「请联系」。"))
        trace = {}
        generate = generator(load_profile("meal_ordering"), trace)
        with patch("grounded_answer.httpx.Client") as client:
            post = client.return_value.__enter__.return_value.post
            post.return_value.raise_for_status.return_value.json.return_value = {
                "message":{"content":'{"answer":"你可以这样做：联系帖主。"}'}}
            self.assertEqual(generate("手机号13812345678", "联系帖主。"), "你可以这样做：联系帖主。")
            self.assertNotIn("13812345678", str(post.call_args))
            import httpx
            post.side_effect = httpx.ConnectError("offline")
            self.assertEqual(generate("怎么取餐", "联系帖主。"), "联系帖主。")

    def test_preferences_isolated_by_profile_community_and_member(self):
        with tempfile.TemporaryDirectory() as temp:
            store = TurnStore(Path(temp)/"turns")
            profile = load_profile("meal_ordering")
            write = Preferences(store, profile, "a", "one")
            write.stage(["light"])
            write.commit()
            self.assertEqual(Preferences(store, profile, "a", "one").read(), ["light"])
            self.assertEqual(Preferences(store, profile, "b", "one").read(), [])
            self.assertEqual(Preferences(store, profile, "a", "two").read(), [])
            self.assertEqual(Preferences(store, load_profile("after_sales"), "a", "one").read(), [])

    def test_gateway_replay_cannot_restore_deleted_preferences(self):
        with tempfile.TemporaryDirectory() as d, patch.dict(os.environ, {
            "AGENT_MODE":"demo", "AGENT_KNOWLEDGE_BACKEND":"sqlite", "AGENT_DATA_DIR":d,
            "AGENT_SERVICE_TOKEN":"test-service-only", "AGENT_INDEX_TOKEN":"",
            "LLM_PROVIDER":"mock","AGENT_CHECKPOINT_DSN":""}):
            with TestClient(create_app(profile=load_profile("meal_ordering"))) as c:
                def turn(session, key, text):
                    r = c.post("/internal/v1/turns", headers={"Authorization":"Bearer test-service-only"},
                               json=dict(communityId="demo", memberId="resident", conversationId=session,
                                         messageId=key, text=text))
                    self.assertEqual(r.status_code, 200, r.text)
                    return r.json()["text"]
                turn("a","1","记住我喜欢清淡")
                self.assertIn("清淡", turn("b","1","查看我的偏好"))
                turn("b","2","删除我的偏好")
                turn("a","1","记住我喜欢清淡")
                self.assertNotIn("清淡", turn("b","3","查看我的偏好"))
