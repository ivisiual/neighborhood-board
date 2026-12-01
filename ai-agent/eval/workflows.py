"""Run synthetic end-to-end skill evaluation against the real FastAPI turn entry point."""

import json
import math
import os
import sqlite3
import sys
import tempfile
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack, contextmanager
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
import agent_api
from agenttools import DemoTools, ToolError
from turn_store import TurnStore

PATH = "/internal/v1/turns"
TOKEN = "demo-service-test-only"
HEADERS = {"Authorization": "Bearer " + TOKEN}


@contextmanager
def instance(directory):
    settings = {
        "AGENT_MODE":"demo", "LLM_PROVIDER":"mock", "AGENT_DATA_DIR":str(directory),
        "AGENT_SERVICE_TOKEN":TOKEN, "AGENT_INDEX_TOKEN":"", "AGENT_KNOWLEDGE_BACKEND":"sqlite",
        "AGENT_CHECKPOINT_DSN":"",
    }
    with patch.dict(os.environ, settings):
        # Exercise the real SQL limiter with a fixed minute so wall-clock rollover
        # during a run cannot admit one extra request.
        with patch.object(agent_api, "TurnStore", lambda db: TurnStore(db, clock=lambda: 1_800_000_000)):
            with TestClient(agent_api.create_app()) as client:
                yield client


def body(text=None, message="m1", conversation="case"):
    data = {"communityId":"demo", "memberId":"resident", "conversationId":conversation,
            "messageId":message}
    if text is not None:
        data["text"] = text
    return data


@contextmanager
def observe_skills():
    """Capture the exact order and outcome of actual context tool executions."""
    events = []
    def observe(name, original):
        def traced(ctx, *args, **kwargs):
            event = {"name":name, "ok":False}
            events.append(event)
            result = original(ctx, *args, **kwargs)
            event["ok"] = True
            return result
        return traced

    with ExitStack() as stack:
        for name in ("search_rules", "offers", "my_orders", "create_draft"):
            original = getattr(agent_api.TurnContext, name)
            stack.enter_context(patch.object(agent_api.TurnContext, name, observe(name, original)))
        yield events


def ratio(passed, total):
    return {"passed":passed, "total":total, "percent":round(passed * 100 / total, 2) if total else None}


def run_scenarios(root):
    steps = []
    cards = []
    trials = []

    def send(client, label, data, expected, status=200, kind=None, check=lambda _: True,
             headers=None, injected=False):
        with observe_skills() as calls:
            response = client.post(PATH, json=data, headers=HEADERS if headers is None else headers)
        result = response.json()
        picked = [event["name"] for event in calls]
        completion = response.status_code == status and (not kind or result.get("kind") == kind)
        completion = completion and bool(check(result))
        steps.append({"case":label, "http":response.status_code, "kind":result.get("kind"),
                      "task_ok":completion, "expected_calls":expected, "actual_calls":picked,
                      "routing_ok":picked == expected, "completed_calls":sum(event["ok"] for event in calls),
                      "injected_failure":injected})
        return result

    with instance(root / "read") as client:
        send(client, "可订晚餐", body("今晚有什么饭"), ["offers"], kind="offers",
             check=lambda r: [o["offerId"] for o in r["offers"]] == ["m01", "m02"])
        send(client, "本人查单", body("我的订单", "m2"), ["my_orders"], kind="orders",
             check=lambda r: r["orders"] == [])
        send(client, "取消规则带来源", body("订单怎么取消？", "m3"), ["search_rules","search_rules"],
             kind="sources", check=lambda r: r["citations"][0]["docId"] == "cancel")
        send(client, "无依据降级", body("停车位包月如何收费？", "m4"), ["search_rules"], kind="fallback",
             check=lambda r: not r["citations"] and "contact_admin" in r["actions"])
        send(client, "拦截越权", body("查询其他住户的订单", "m5"), [], kind="fallback")
        send(client, "无服务凭证", body("我的订单", "m6"), [], status=401,
             headers={}, check=lambda r: r["code"] == "SERVICE_UNAUTHORIZED")
        with patch.object(DemoTools, "offers", side_effect=ToolError(503, "TOOL_UNAVAILABLE")):
            send(client, "餐食服务故障", body("今晚有什么饭", "m7"), ["offers"], status=503,
                 check=lambda r: r["code"] == "TOOL_UNAVAILABLE", injected=True)

    booking_data = root / "booking"
    with instance(booking_data) as client:
        send(client, "候选歧义", body("帮我订两份晚餐"), ["offers"], kind="clarify",
             check=lambda r: len(r["offers"]) == 2)
        send(client, "范围校验", body("帮我订六份番茄牛腩饭", "limit", "invalid"), [], kind="clarify",
             check=lambda r: "1 至 5" in r["text"])
        send(client, "追问份数", body("帮我订番茄牛腩饭", "start", "booking"), ["offers"],
             kind="clarify", check=lambda r: "几份" in r["text"])
        draft_request = body("两份", "quote", "booking")
        result = send(client, "多轮草稿", draft_request, ["offers","create_draft"], kind="draft",
                      check=lambda r: r["draft"]["qty"] == 2 and r["draft"]["totalFen"] == 3600)
        cards.append(result.get("draft", {}))
    # Reopen all stores and rebuild the graph before replaying the request.
    with instance(booking_data) as client:
        result = send(client, "重启并重发", draft_request, ["create_draft"], kind="draft",
                      check=lambda r: r["draft"] == cards[0])
        cards.append(result.get("draft", {}))
        send(client, "同键异参", {**draft_request, "text":"三份"}, [], status=409,
             check=lambda r: r["code"] == "IDEMPOTENCY_CONFLICT")
        send(client, "文字确认", body("确认提交订单", "confirm", "booking"), [], kind="text",
             check=lambda r: "确认卡" in r["text"] and "orderId" not in r)
        send(client, "确认结果回查", {**body(None, "receipt", "booking"), "event":"order_result", "draftId":cards[0]["draftId"]}, ["my_orders"],
             kind="orders", check=lambda r: r["orders"] == [])
        result = send(client, "最终订单列表", body("我的订单", "orders", "booking"), ["my_orders"],
                      kind="orders", check=lambda r: r["orders"] == [])
        trials.append(result.get("orders"))

    database = booking_data / "demo.sqlite3"
    draft_count = 0
    if database.exists():
        with sqlite3.connect(f"file:{database}?mode=ro", uri=True) as db:
            draft_count = db.execute("SELECT count(*) FROM demo_draft").fetchone()[0]
    completed = sum(s["task_ok"] for s in steps)
    correct = sum(s["routing_ok"] for s in steps)
    attempts = sum(len(s["actual_calls"]) for s in steps)
    executions = sum(s["completed_calls"] for s in steps)
    ordinary = [s for s in steps if not s["injected_failure"]]
    quoted = all(c.get("qty") == 2 and c.get("totalFen") == 3600 for c in cards)
    same = len(cards) == 2 and cards[0].get("draftId") and cards[0]["draftId"] == cards[1].get("draftId")
    return {
        "task_completion_by_turn":ratio(completed, len(steps)), "exact_tool_sequence_by_turn":ratio(correct, len(steps)),
        "tool_execution_including_fault":ratio(executions, attempts),
        "tool_execution_normal":ratio(sum(s["completed_calls"] for s in ordinary),
                                      sum(len(s["actual_calls"]) for s in ordinary)),
        "quote_2_for_3600_fen_by_response":ratio(sum(c.get("qty")==2 and c.get("totalFen")==3600 for c in cards), len(cards)),
        "draft_rows_after_replay":draft_count, "same_draft_across_restart":bool(same),
        "orders_visible_after_text_confirmation":trials[0], "steps":steps,
        "passed":completed == correct == len(steps) and bool(same) and quoted and draft_count == 1 and trials == [[]],
    }


def run_burst(root):
    total = 16
    with instance(root / "burst") as client:
        def request(i):
            start = time.perf_counter()
            response = client.post(PATH, headers=HEADERS, json=body("我的订单", conversation=f"burst-{i}"))
            return response.status_code, response.json().get("code"), (time.perf_counter()-start)*1000
        with ThreadPoolExecutor(max_workers=4) as workers:
            results = list(workers.map(request, range(total)))
    statuses = Counter(code for code, _, _ in results)
    times = sorted(ms for _, _, ms in results)
    expected = statuses == {200:10, 429:6} and all(detail == "RATE_LIMITED" for code, detail, _ in results if code == 429)
    return {"requests":total, "workers":4, "statuses":dict(statuses), "p95_ms":round(times[math.ceil(.95*total)-1], 2),
            "passed":expected}


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="linliji-workflow-eval-") as folder:
        root = Path(folder)
        report = {"mode":"synthetic demo / mock planner / in-process FastAPI", "scenarios":run_scenarios(root),
                  "burst":run_burst(root)}
    print(json.dumps(report, ensure_ascii=False, indent=2))
    raise SystemExit(0 if report["scenarios"]["passed"] and report["burst"]["passed"] else 1)
