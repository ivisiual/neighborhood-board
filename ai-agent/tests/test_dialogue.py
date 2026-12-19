"""Resident dialogue over the real turn endpoint, plus planner boundaries."""

import json
import os
import tempfile
import unittest
from contextlib import ExitStack
from datetime import date
from pathlib import Path
from unittest.mock import patch

import httpx
from fastapi.testclient import TestClient

from agent_api import TurnContext, create_app
from agentflow import build_flow
from planner import FunctionPlanner
from agent_profile import load_profile


TOKEN = "demo-service-test-only"
HEADERS = {"Authorization": "Bearer " + TOKEN}
ROOT = Path(__file__).resolve().parents[1]


def play(profile, turns, directory=None):
    loaded = profile if not isinstance(profile, str) else load_profile(profile)
    if directory is None:
        directory = tempfile.mkdtemp(prefix="agent-dialogue-")
    settings = {
        "AGENT_MODE": "demo", "LLM_PROVIDER": "mock", "AGENT_DATA_DIR": directory,
        "AGENT_SERVICE_TOKEN": TOKEN, "AGENT_INDEX_TOKEN": "",
        "AGENT_KNOWLEDGE_BACKEND": "sqlite", "AGENT_CHECKPOINT_DSN": "",
    }
    results = []
    with patch.dict(os.environ, settings, clear=True):
        with TestClient(create_app(profile=loaded)) as client:
            for index, turn in enumerate(turns, 1):
                events = []

                def observe(name, original, bucket=events):
                    def traced(ctx, *args, **kwargs):
                        bucket.append(name)
                        return original(ctx, *args, **kwargs)
                    return traced

                with ExitStack() as stack:
                    for name in ("search_rules", "offers", "meal_popularity", "my_orders", "create_draft"):
                        original = getattr(TurnContext, name)
                        stack.enter_context(patch.object(TurnContext, name, observe(name, original)))
                    response = client.post("/internal/v1/turns", headers=HEADERS, json={
                        "communityId": "demo", "memberId": "resident",
                        "conversationId": turn.get("conversation", "case"),
                        "messageId": turn.get("message", f"m{index}"),
                        "text": turn["text"],
                    })
                results.append({"status": response.status_code, "body": response.json(), "tools": events})
    return results


def assert_turn(test, turn, result):
    test.assertEqual(result["status"], 200, result["body"])
    body = result["body"]
    test.assertEqual(body["kind"], turn["kind"], body)
    test.assertEqual(result["tools"], turn["tools"], body)
    test.assertEqual(body.get("event"), turn.get("event"))
    for snippet in turn.get("contains", []):
        test.assertIn(snippet, body["text"])
    for snippet in turn.get("absent", []):
        test.assertNotIn(snippet, json.dumps(body, ensure_ascii=False))
    if "doc" in turn:
        test.assertEqual(body["citations"][0]["docId"], turn["doc"])
    if "section" in turn:
        test.assertEqual(body["citations"][0]["section"], turn["section"])
    if "qty" in turn:
        test.assertEqual(body["draft"]["qty"], turn["qty"])
    if turn["kind"] != "draft":
        test.assertNotIn("draft", body)
    if turn["kind"] == "text":
        test.assertNotIn("actions", body)
        test.assertNotIn("event", body)


class DialogueScriptTest(unittest.TestCase):
    def test_profile_eval_scripts(self):
        for name in ("meal_ordering", "after_sales"):
            data = json.loads((ROOT / "profiles" / name / "eval" / "cases.json").read_text())
            for script in data["scripts"]:
                turns = [{"conversation": script["name"], **turn, "message": f"m{i}"}
                         for i, turn in enumerate(script["turns"], 1)]
                results = play(name, turns)
                for turn, result in zip(turns, results):
                    with self.subTest(profile=name, script=script["name"], text=turn["text"]):
                        assert_turn(self, turn, result)

    def test_resident_knowledge_questions(self):
        cases = json.loads((ROOT / "profiles/meal_ordering/eval/knowledge.json").read_text())
        expected = [{"text": text, "kind": "sources", "doc": doc, "section": section,
                     "tools": ["search_rules", "search_rules"], "event": "faq_answered"}
                    for text, doc, section in cases["sources"]]
        expected.extend({"text": text, "kind": "fallback", "tools": ["search_rules"], "event": "faq_unanswered"}
                        for text in cases["no_evidence"])
        expected.extend({"text": text, "kind": kind, "tools": [skill], "event": None}
                        for text, kind, skill in cases["live"])
        expected.extend({"text": text, "kind": "fallback", "tools": [], "event": None}
                        for text in cases["private"])
        for turn in expected:
            with self.subTest(text=turn["text"]):
                result, = play("meal_ordering", [turn])
                assert_turn(self, turn, result)
                if turn["kind"] == "sources":
                    self.assertEqual(result["body"]["text"], result["body"]["citations"][0]["quote"])
                else:
                    self.assertEqual(result["body"]["citations"], [])

    def test_policy_questions_that_mention_booking_or_price_tools(self):
        # A confirmation card describes a workflow. Merely referencing it does not
        # authorize creating a draft or looking up the price of a live meal offer.
        cases = [
            ("留言底下的房间号是必填项吗？", "community_comments", "选填住址和历史私密留言"),
            ("邻居在帖子里说脏话，该怎么处理？", "community_charter", "看到不当内容怎么办"),
            ("买旧桌子也能点餐食预订按钮吗？", "community_market", "闲置转让怎么约"),
            ("碰头的时候是当面付钱还是在小程序里付？", "payment", "付款方式"),
            ("订餐确认卡会列单价和合计吗？", "payment", "单价和份数"),
            ("填了草稿会提前锁住剩下的餐吗？", "quantity", "草稿与实际扣减"),
            ("同一张餐食帖，一单最多能订多少份？", "quantity", "每单份数与餐别"),
            ("收到邻居邀请以后还要管理员批准吗？", "admission", "邀请与审核"),
            ("去哪儿撤销刚才的订单？", "cancel", "取消入口与操作"),
            ("这笔订单已经完成，还能重新取消吗？", "cancel", "取消后的库存与订单状态"),
        ]
        for question, document, section in cases:
            with self.subTest(question=question):
                expected = {"text": question, "kind": "sources", "doc": document, "section": section,
                            "tools": ["search_rules", "search_rules"], "event": "faq_answered"}
                result, = play("meal_ordering", [expected])
                assert_turn(self, expected, result)

    def test_pickup_visibility_and_unpublished_charge_in_one_conversation(self):
        questions = ["到了取餐点找不到人怎么办？", "没勾匿名，邻居能看到我的名字吗？", "迟到一小时扣多少钱？"]
        pickup, name, charge = play("meal_ordering", [{"text": q} for q in questions])
        self.assertEqual(pickup["body"]["citations"][0]["section"], "到场后找不到帖主")
        self.assertEqual(name["body"]["citations"][0]["section"], "匿名留言谁能看到")
        self.assertIn("正文和群昵称", name["body"]["text"])
        self.assertEqual(charge["tools"], ["search_rules"])
        self.assertEqual(charge["body"]["event"], "faq_unanswered")
        self.assertEqual(charge["body"]["kind"], "fallback")
        self.assertIn("收费标准", charge["body"]["text"])
        self.assertEqual(charge["body"]["citations"], [])

    def test_published_late_charge_answers_with_the_amount_in_the_source(self):
        # Synthetic acceptance fixture. Never publish this rate to a real community.
        profile = load_profile("meal_ordering")
        rule = "取餐迟到满一小时，每笔收取 2 元。"
        profile.documents.append({"id": "test_rate", "title": "测试专用取餐约定", "version": 1,
                                  "sections": [{"section": "超时收费", "text": rule}]})
        results = play(profile, [{"text": "迟到一小时扣多少钱？"}, {"text": "赶不上约好的取饭时间怎么办？"}])
        charge, late = [row["body"] for row in results]
        self.assertEqual(charge["text"], rule)
        self.assertEqual(charge["citations"][0]["docId"], "test_rate")
        self.assertEqual(late["citations"][0]["section"], "迟到或无法赴约")

    def test_general_lateness_guidance_cannot_supply_a_waiting_time(self):
        expected = {"text": "迟到的人，大家要等多久才算爽约？", "kind": "fallback",
                    "tools": ["search_rules"], "event": "faq_unanswered"}
        result, = play("meal_ordering", [expected])
        assert_turn(self, expected, result)
        self.assertEqual(result["body"]["citations"], [])

    def test_incidental_policy_topic_preserves_explicit_order_request(self):
        response, = play("meal_ordering", [{"text": "赶不上做饭，帮我订番茄牛腩饭"}])
        self.assertEqual(response["tools"], ["offers"])
        self.assertEqual(response["body"]["kind"], "clarify")
        self.assertIn("番茄牛腩饭", response["body"]["text"])

    def test_paraphrases_outside_the_documented_examples(self):
        cases = [
            ("pure", {"text": "周末会下雨吗", "kind": "text", "contains": ["查不了实时天气"],
                      "tools": [], "event": None}),
            ("menu", {"text": "有啥吃的", "kind": "offers", "contains": ["番茄牛腩饭", "时蔬饭"],
                      "tools": ["offers"], "event": None}),
            ("price", {"text": "牛腩那份卖多少钱", "kind": "offers", "contains": ["18.00"],
                       "tools": ["offers"], "event": None}),
            ("movies", {"text": "附近影院今晚有排片吗", "kind": "text", "contains": ["电影场次"],
                        "absent": ["番茄牛腩饭"], "tools": [], "event": None}),
            ("mixed", {"text": "查一下金价，再看看今晚吃什么", "kind": "offers",
                       "contains": ["金价", "番茄牛腩饭"], "tools": ["offers"], "event": None}),
            ("confirm", {"text": "现在就确认下单", "kind": "text", "contains": ["还没有待确认的预订"],
                         "absent": ["确认卡"], "tools": [], "event": None}),
        ]
        for name, turn in cases:
            with self.subTest(text=turn["text"]):
                assert_turn(self, turn, play("meal_ordering", [{**turn, "conversation": name}])[0])

        resumed = play("meal_ordering", [
            {"text": "帮我订番茄牛腩饭", "conversation": "resume"},
            {"text": "取消规则是什么", "conversation": "resume", "kind": "sources", "doc": "cancel",
             "contains": ["取消订单"], "tools": ["search_rules", "search_rules"], "event": "faq_answered"},
            {"text": "晚饭来两份", "conversation": "resume", "kind": "draft", "qty": 2,
             "tools": ["offers", "create_draft"], "event": None},
        ])
        assert_turn(self, resumed[1]["body"] and {
            "kind": "sources", "doc": "cancel", "contains": ["取消订单"],
            "tools": ["search_rules", "search_rules"], "event": "faq_answered",
        }, resumed[1])
        assert_turn(self, {"kind": "draft", "qty": 2, "tools": ["offers", "create_draft"], "event": None},
                    resumed[2])

        dropped = play("meal_ordering", [
            {"text": "帮我订番茄牛腩饭", "conversation": "drop"},
            {"text": "先不订了", "conversation": "drop"},
            {"text": "两份", "conversation": "drop"},
            {"text": "晚餐两份", "conversation": "drop"},
        ])
        self.assertIn("先到这里", dropped[1]["body"]["text"])
        self.assertEqual(dropped[1]["tools"], [])
        for result in dropped[2:]:
            self.assertNotEqual(result["body"].get("kind"), "draft", result["body"])
            self.assertNotIn("create_draft", result["tools"])
            self.assertNotIn("draft", result["body"])

        changed = play("meal_ordering", [
            {"text": "帮我订晚餐番茄牛腩饭，两份改成一份", "conversation": "edit"},
        ])[0]
        self.assertEqual(changed["body"]["kind"], "draft")
        self.assertEqual(changed["body"]["draft"]["qty"], 1)
        self.assertEqual(changed["tools"], ["offers", "create_draft"])

        paused = play("meal_ordering", [
            {"text": "帮我订番茄牛腩饭", "conversation": "pause"},
            {"text": "我想取消", "conversation": "pause"},
            {"text": "晚餐两份", "conversation": "pause"},
        ])
        self.assertEqual(paused[1]["body"]["kind"], "clarify")
        self.assertIn("结束这次预订", paused[1]["body"]["text"])
        self.assertEqual(paused[1]["tools"], [])
        self.assertEqual(paused[2]["body"]["draft"]["qty"], 2)

    def test_menu_outage_names_the_order_service(self):
        from agenttools import DemoTools, ToolError
        directory = tempfile.mkdtemp(prefix="agent-outage-")
        settings = {
            "AGENT_MODE": "demo", "LLM_PROVIDER": "mock", "AGENT_DATA_DIR": directory,
            "AGENT_SERVICE_TOKEN": TOKEN, "AGENT_INDEX_TOKEN": "",
            "AGENT_KNOWLEDGE_BACKEND": "sqlite", "AGENT_CHECKPOINT_DSN": "",
        }
        with patch.dict(os.environ, settings, clear=True), \
                patch.object(DemoTools, "offers", side_effect=ToolError(503, "TOOL_UNAVAILABLE")), \
                TestClient(create_app(profile=load_profile("meal_ordering"))) as client:
            response = client.post("/internal/v1/turns", headers=HEADERS, json={
                "communityId": "demo", "memberId": "resident", "conversationId": "out",
                "messageId": "m1", "text": "今晚有什么饭",
            })
        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.json()["code"], "TOOL_UNAVAILABLE")
        self.assertIn("连上订单服务", response.json()["message"])


class PlannerBoundaryTest(unittest.TestCase):
    def test_same_name_different_prices_stay_read_only(self):
        class Menu:
            def __init__(self):
                self.calls = []
                self.menu = [
                    dict(offerId="lunch", title="番茄牛腩饭", remainingQty=4, unitPriceFen=1800,
                         slots=["lunch"], serviceDate="2026-12-02"),
                    dict(offerId="dinner", title="番茄牛腩饭", remainingQty=4, unitPriceFen=2200,
                         slots=["dinner"], serviceDate="2026-12-02"),
                ]

            def today(self):
                return date(2026, 12, 2)

            def offers(self, *, day=None, slot=None):
                self.calls.append("offers")
                return self.menu

            def create_draft(self, offer, slot, qty):
                raise AssertionError("price question must not write a draft")

        menu = Menu()
        reply = build_flow().invoke({"text": "番茄牛腩饭多少钱？", "context": menu, "memory": {}})["reply"]
        self.assertEqual(reply["kind"], "offers")
        self.assertIn("18.00", reply["text"])
        self.assertIn("22.00", reply["text"])
        self.assertIn("哪一餐", reply["text"])
        self.assertEqual(menu.calls, ["offers"])

    def test_unseen_weather_never_reaches_the_model(self):
        class Quiet:
            def __init__(self):
                self.calls = []

            def offers(self, *, day=None, slot=None):
                self.calls.append("offers")
                return []

            def search_rules(self, query):
                self.calls.append("search")
                return []

            def my_orders(self, draft_id=None):
                self.calls.append("orders")
                return []

            def create_draft(self, offer, slot, qty):
                self.calls.append("draft")
                return {}

        def explode(request):
            raise AssertionError(request.content)

        planner = FunctionPlanner("openai", "test", "example", transport=httpx.MockTransport(explode))
        tools = Quiet()
        reply = build_flow(planner).invoke({"text": "周末会下雨吗", "context": tools, "memory": {}})["reply"]
        self.assertEqual(reply["kind"], "text")
        self.assertIn("查不了实时天气", reply["text"])
        self.assertEqual(tools.calls, [])
        self.assertNotIn("event", reply)
