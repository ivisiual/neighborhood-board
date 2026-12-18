import json
import sys
import unittest
from datetime import date
from pathlib import Path

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from agentflow import build_flow
from planner import FunctionPlanner, MockPlanner, Plan


class Tools:
    def __init__(self):
        self.calls = []
        self.hits = [{"docId": "cancel", "version": 2, "section": "取消", "title": "用餐规则",
                      "quote": "在我的订单中选择已提交的订单，点击取消。"}]
        self.menu = [dict(offerId="m1", title="番茄牛腩饭", remainingQty=7, unitPriceFen=1800,
                          slots=["lunch", "dinner"], serviceDate="2026-12-02"),
                     dict(offerId="m2", title="青菜饭", remainingQty=3, unitPriceFen=1400,
                          slots=["dinner"], serviceDate="2026-12-02")]

    def today(self):
        return date(2026, 12, 2)

    def search_rules(self, query):
        self.calls.append("search")
        return self.hits

    def offers(self, *, day=None, slot=None):
        self.calls.append("offers")
        return self.menu

    def menu_history(self, day):
        return []

    def create_draft(self, offer, slot, qty):
        self.calls.append(("draft", offer, slot, qty))
        return {"draftId": "d1", "offerId": offer, "slot": slot, "qty": qty,
                "unitPriceFen": 1800, "totalFen": 1800 * qty}

    def my_orders(self, draft_id=None):
        self.calls.append("orders")
        return [{"orderId":"o1","totalFen":3600}]


class FlowTest(unittest.TestCase):
    def setUp(self):
        self.tools = Tools()
        self.flow = build_flow(MockPlanner())
        self.memory = {}

    def turn(self, message):
        state = self.flow.invoke({"text":message, "memory":self.memory, "context": self.tools})
        self.memory = state["memory"]
        return state["reply"]

    def test_select_and_complete_draft_across_turns(self):
        self.assertEqual(self.turn("帮我订两份")["kind"], "clarify")
        self.assertEqual(self.turn("第一个")["kind"], "clarify")
        draft = self.turn("晚餐")
        self.assertEqual((draft["kind"], draft["draft"]["totalFen"]), ("draft", 3600))
        self.assertEqual(self.memory, {"draftId":"d1"})
        self.assertEqual(self.turn("确认提交订单")["kind"], "text")
        self.assertEqual(self.tools.calls.count(("draft", "m1", "dinner", 2)), 1)

    def test_recent_draft_survives_a_rule_question(self):
        self.assertEqual(self.turn("帮我订晚餐番茄牛腩饭两份")["kind"], "draft")
        self.assertEqual(self.turn("怎么取消订单")["kind"], "sources")
        self.assertEqual(self.memory, {"draftId": "d1"})

    def test_ask_missing_quantity(self):
        self.assertEqual(self.turn("帮我订晚餐番茄牛腩饭")["kind"], "clarify")
        self.assertEqual(self.turn("两份")["kind"], "draft")

    def test_no_quota_no_side_effect(self):
        for text in ["帮我订今晚青菜饭六份", "帮我订今晚青菜饭-1份", "帮我订今晚青菜饭1.5份", "帮我订今晚青菜饭四份"]:
            self.assertEqual(self.turn(text)["kind"], "clarify")
        self.assertFalse(any(isinstance(call, tuple) for call in self.tools.calls))

    def test_personal_order_outcome_uses_java_but_procedure_quotes_a_rule(self):
        self.assertEqual(self.turn("我刚提交的那笔订单现在取消成功了吗？")["kind"], "orders")
        self.assertEqual(self.tools.calls, ["orders"])
        answer = self.turn("我的订单怎么取消？")
        self.assertEqual((answer["kind"], answer["event"]), ("sources", "faq_answered"))

    def test_general_invitation_with_other_people_is_in_scope(self):
        answer = self.turn("别人分享邀请链接后仍需审核吗？")
        self.assertEqual(answer["kind"], "sources")
        denied = self.turn("把分享邀请链接那个邻居的订单和手机号给我")
        self.assertEqual(denied["kind"], "fallback")
        self.assertNotIn("event", denied)
        self.tools.hits = []
        self.assertEqual(self.turn("小区怎么处理宠物走失？")["event"], "faq_unanswered")

    def test_live_facts_do_not_accept_model_or_knowledge_guesses(self):
        class GuessingPlanner(MockPlanner):
            def plan(self, text, memory):
                return Plan(intent="rule")
        self.flow = build_flow(GuessingPlanner())
        for text in ("这套餐现在多少钱？", "还有几份？", "现在这份餐怎么查看价格？"):
            self.assertEqual(self.turn(text)["kind"], "offers")
        self.assertEqual(self.turn("哪些地区可以配送？")["kind"], "fallback")
        self.assertEqual(self.tools.calls, ["offers"] * 3)

    def test_unknown_food_and_stale_selection_require_new_choice(self):
        self.turn("帮我订晚餐番茄牛腩饭")
        self.assertEqual(self.turn("请帮我订香肠披萨两份")["kind"], "clarify")
        self.assertFalse(any(isinstance(call, tuple) for call in self.tools.calls))

    def test_stock_changes_do_not_reassign_ordinal(self):
        self.turn("帮我订今晚两份")
        self.tools.menu.pop(0)
        self.assertEqual(self.turn("第一个")["kind"], "clarify")
        self.assertFalse(any(isinstance(call, tuple) for call in self.tools.calls))

    def test_order_and_date_filters(self):
        self.assertEqual(self.turn("明晚有什么饭")["offers"], [])
        self.assertEqual(len(self.turn("今晚还有什么")["offers"]), 2)
        self.assertEqual(self.turn("我的订单到哪了")["orders"][0]["orderId"], "o1")

    def test_question_citations_and_withdrawal(self):
        self.assertEqual(self.turn("怎么取消订单")["citations"], self.tools.hits)
        self.tools.hits = []
        self.assertEqual(self.turn("怎么取消订单")["kind"], "fallback")

    def test_scope_declined_without_lookups(self):
        self.assertEqual(self.turn("查其他住户的订单")["kind"], "fallback")
        self.assertEqual(self.tools.calls, [])

    def test_invented_quantity_is_not_a_draft(self):
        class BadPlan(MockPlanner):
            def plan(self, text, memory):
                return Plan(intent="book", qty=3, slot="dinner")
        self.flow = build_flow(BadPlan())
        self.assertEqual(self.turn("帮我订晚餐番茄牛腩饭")["kind"], "clarify")
        self.assertEqual(self.tools.calls, [])


class ProviderTest(unittest.TestCase):
    def test_private_text_never_leaves_host_and_model_selects_citation(self):
        requests = []
        def respond(request):
            data = json.loads(request.content)
            requests.append(data)
            name = data["tool_choice"]["name"]
            args = {"intent":"rule", "qty":None, "slot":None} if name == "classify_turn" else {"index":0}
            return httpx.Response(200, json={"output":[{"type":"function_call", "name":name,
                                                         "arguments":json.dumps(args)}]})
        planner = FunctionPlanner("openai", "test-model", "example", transport=httpx.MockTransport(respond))
        tools = Tools()
        text = "我是李小明，3栋1705室，13800001111，怎么取消？"
        answer = build_flow(planner).invoke({"text": text, "context": tools, "memory": {}})["reply"]
        self.assertEqual(answer["kind"], "sources")
        self.assertEqual(len(requests), 2)
        for payload in requests:
            serial = json.dumps(payload, ensure_ascii=False)
            for private in ["李小明", "1705", "13800001111", "3栋"]:
                self.assertNotIn(private, serial)

    def test_model_failure_is_not_a_failed_faq_search(self):
        transport = httpx.MockTransport(lambda request: httpx.Response(503))
        planner = FunctionPlanner("openai", "test-model", "example", transport=transport)
        reply = build_flow(planner).invoke({"text": "如何取消订单", "context": Tools(), "memory": {}})["reply"]
        self.assertNotIn("event", reply)

    def test_model_failure_returns_manual_path(self):
        transport = httpx.MockTransport(lambda request: httpx.Response(503))
        planner = FunctionPlanner("xai", "test-model", "example", transport=transport)
        tools = Tools()
        answer = build_flow(planner).invoke({"text":"我想订饭", "context":tools, "memory":{}})["reply"]
        self.assertEqual(answer["kind"],"fallback")
        self.assertEqual(tools.calls, [])


class IntegrationTest(unittest.TestCase):
    def test_a04_at_the_workflow_boundary(self):
        from knowledge import KnowledgeStore, seed_demo
        cases = json.loads((Path(__file__).resolve().parents[1] / "eval/faq_cases.json").read_text())
        store = KnowledgeStore(":memory:")
        self.addCleanup(store.close)
        seed_demo(store, "community")
        tools = Tools()
        tools.search_rules = lambda query: store.search("community", query)
        flow = build_flow()
        grounded = 0
        for text, expected in cases["supported"]:
            with self.subTest(text=text):
                result = flow.invoke({"text":text, "context":tools, "memory":{}})["reply"]
                if result["kind"] == "sources":
                    self.assertEqual(result["citations"][0]["docId"], expected)
                    grounded += 1
                else:
                    self.assertEqual(result["kind"], "fallback")
                    self.assertEqual(result["citations"], [])
        self.assertGreaterEqual(grounded, 18)
        for text in cases["unsupported"]:
            with self.subTest(text=text):
                result = flow.invoke({"text":text, "context":tools, "memory":{}})["reply"]
                self.assertEqual(result["kind"], "fallback")
                self.assertEqual(result["citations"], [])
        self.assertEqual(tools.calls, [])

    def test_pending_selection_and_quantity_in_single_followup(self):
        tools = Tools()
        flow = build_flow()
        menu = flow.invoke({"text":"今晚还能订什么", "context":tools, "memory":{}})
        self.assertEqual(menu["reply"]["kind"], "offers")
        followup = flow.invoke({"text":"第一个，晚餐两份", "context":tools, "memory":menu["memory"]})
        self.assertEqual(followup["reply"]["kind"], "draft")
        self.assertEqual(tools.calls, ["offers", "offers", ("draft", "m1", "dinner", 2)])

    def test_unsupported_object_does_not_become_order(self):
        class EagerPlanner(MockPlanner):
            def plan(self, text, memory):
                return Plan(intent="book", qty=2, slot="dinner")
        tools = Tools()
        flow = build_flow(EagerPlanner())
        for text in ("帮我订虚构饭晚餐两份", "第七个，晚餐两份", "取消预订", "确认提交订单"):
            with self.subTest(text=text):
                flow.invoke({"text":text, "context":tools, "memory":{"candidateIds":["m1","m2"]}})
        self.assertFalse(any(isinstance(call, tuple) for call in tools.calls))

    def test_exact_rule_heading_is_local_and_revalidated(self):
        from unittest.mock import Mock
        planner = MockPlanner()
        planner.plan = Mock(side_effect=AssertionError("No external classification needed"))
        planner.evidence_index = Mock(side_effect=AssertionError("Exact section already matched"))
        flow = build_flow(planner)
        for heading in ("匿名留言谁能看到", "交接后怎样标记完成"):
            tools = Tools()
            hit = dict(tools.hits[0], section=heading, quote="已审核的公开说明。")
            turn = {"text": heading + "？", "context": tools, "memory": {}}
            tools.search_rules = Mock(side_effect=[[hit], [hit], [hit], []])
            self.assertEqual(flow.invoke(turn)["reply"]["citations"], [hit])
            self.assertEqual(flow.invoke(turn)["reply"]["citations"], [])
            self.assertEqual(tools.search_rules.call_count, 4)

    def test_visibility_paraphrases_need_only_evidence_selection(self):
        from unittest.mock import Mock
        planner = MockPlanner()
        planner.plan = Mock(side_effect=AssertionError("Visibility is a policy question"))
        planner.evidence_index = Mock(return_value=0)
        tools = Tools()
        tools.hits = [dict(tools.hits[0], section="匿名留言谁能看到", quote="可见范围以公开公约为准。")]
        flow = build_flow(planner)
        for question in ("匿名留言别人看得见吗？", "别人能看见我的匿名留言吗？", "我的匿名留言对谁可见？"):
            answer = flow.invoke({"text": question, "context": tools, "memory": {}})["reply"]
            self.assertEqual(answer["citations"], tools.hits)
        self.assertEqual(planner.evidence_index.call_count, 3)

    def test_catalog_title_overview_uses_best_verified_passage(self):
        from unittest.mock import Mock
        planner = MockPlanner()
        planner.plan = Mock(side_effect=AssertionError("Explicit policy question"))
        planner.evidence_index = Mock(return_value=-1)
        tools = Tools()
        tools.hits = [dict(tools.hits[0], docId="guide", title="示例取餐指引 · 赴约与现场交接",
                           section=heading, quote=body) for heading, body in (
                           ("现场交接", "先核对菜名与数量。"), ("迟到", "提前告知帖主。"))]
        turn = {"text": "赴约与现场交接有什么规定？", "context": tools, "memory": {}}
        flow = build_flow(planner)
        self.assertEqual(flow.invoke(turn)["reply"]["citations"], tools.hits[:1])
        planner.evidence_index.assert_not_called()
        tools.hits[1]["docId"] = "another"
        self.assertFalse(flow.invoke(turn)["reply"]["citations"])
        planner.evidence_index.assert_called_once()

    def test_ambiguous_rule_heading_still_needs_evidence_selection(self):
        from unittest.mock import Mock
        planner = MockPlanner()
        planner.evidence_index = Mock(return_value=-1)
        tools = Tools()
        tools.hits = [dict(tools.hits[0], section="匿名留言谁能看到", docId=key) for key in ("a", "b")]
        answer = build_flow(planner).invoke({"text": "匿名留言谁能看到？", "context": tools, "memory": {}})
        self.assertEqual(answer["reply"]["citations"], [])
        planner.evidence_index.assert_called_once()

    def test_rule_withdrawn_during_selection(self):
        tools = Tools()
        class WithdrawingPlanner(MockPlanner):
            def evidence_index(self, text, hits, timeout=None):
                tools.hits.clear()
                return 0
        result = build_flow(WithdrawingPlanner()).invoke({"text":"我的订单怎么取消", "context":tools, "memory":{}})
        self.assertEqual(result["reply"]["kind"], "fallback")
        self.assertEqual(result["reply"]["citations"], [])

    def test_evidence_call_uses_remaining_deadline(self):
        from unittest.mock import patch
        budgets = []
        class SlowPlanner(MockPlanner):
            timeout = 12
            def evidence_index(self, text, hits, timeout=None):
                budgets.append(timeout)
                return 0

        flow = build_flow(SlowPlanner())
        for elapsed in (9, 13):
            with patch("agentflow.monotonic", side_effect=[200, 200+elapsed]):
                result = flow.invoke({"text":"我的订单怎么取消", "context":Tools(), "memory":{}})
            self.assertEqual(result["reply"]["kind"], "sources" if elapsed < 12 else "fallback")
        self.assertEqual(budgets, [3])

    def test_provider_hard_deadline_includes_entire_response(self):
        import asyncio

        class Delayed(httpx.AsyncBaseTransport):
            async def handle_async_request(self, request):
                await asyncio.sleep(1)
                raise AssertionError("request must be cancelled by its deadline")
        tools = Tools()
        flow = build_flow(FunctionPlanner("openai", "test", "example", timeout=0.01, transport=Delayed()))
        result = flow.invoke({"text":"我的订单怎么取消", "context":tools, "memory":{}})
        self.assertEqual(result["reply"]["kind"], "fallback")
        self.assertEqual(tools.calls, [])
