"""Check signed Agent HTTP replies against the backend's internal and public OpenAPI files."""

import argparse
import json
import os
import re
import sys
from datetime import datetime, timedelta
from functools import partial
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from uuid import uuid4
from zoneinfo import ZoneInfo

import httpx
import yaml
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.testclient import TestClient
from jsonschema import Draft7Validator, FormatChecker

MODULE = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(MODULE / "src"), str(MODULE / "tests")]
from agent_api import create_app
from agenttools import JavaTools
from test_delegation import delegation_settings, issue_test_token

TURN = "/internal/v1/turns"
CHAT = "/api/v1/chat/messages"
KNOWLEDGE = "/internal/v1/knowledge/{community}/{doc_id}"


FORMATS = FormatChecker()


@FORMATS.checks("date-time", raises=ValueError)
def offset_timestamp(value):
    # jsonschema enables its built-in date-time validator only with an optional extra.
    if not isinstance(value, str):
        return True
    pattern = r"\d{4}-\d{2}-\d{2}[Tt]\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:[Zz]|[+-]\d{2}:\d{2})"
    return bool(re.fullmatch(pattern, value) and datetime.fromisoformat(value.upper()).utcoffset() is not None)


def openapi_schema(value):
    """OpenAPI 3.0 uses nullable instead of a JSON Schema union with null."""
    if isinstance(value, list):
        return [openapi_schema(item) for item in value]
    if not isinstance(value, dict):
        return value
    converted = {key: openapi_schema(child) for key, child in value.items()}
    if converted.pop("nullable", False) and isinstance(converted.get("type"), str):
        converted["type"] = [converted["type"], "null"]
    return converted


class Contract:
    def __init__(self, filename):
        self.doc = openapi_schema(yaml.safe_load(filename.read_text(encoding="utf-8")))

    def media(self, path, method, status):
        op = self.doc["paths"][path][method]
        item = op["requestBody"] if status is None else op["responses"][str(status)]
        if "$ref" in item:
            item = self.doc["components"]["responses"][item["$ref"].rsplit("/", 1)[-1]]
        return item["content"]["application/json"]

    def validator(self, path, method, status):
        schema = self.media(path, method, status)["schema"]
        return Draft7Validator({"components": self.doc["components"], **schema}, format_checker=FORMATS)


def require(condition, message):
    if not condition:
        raise AssertionError(message)


def check_suite(internal, public, tmp):
    community, member, conversation, doc_id = (str(uuid4()) for _ in range(4))
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    token = issue_test_token(key, member, community, conversation)
    settings = {**delegation_settings(tmp, key), "AGENT_MODE": "java", "LLM_PROVIDER": "mock",
                "AGENT_DATA_DIR": tmp, "JAVA_BASE_URL": "https://contract-java.invalid",
                "AGENT_SERVICE_TOKEN": "contract-agent-service", "JAVA_SERVICE_TOKEN": "contract-java-service",
                "AGENT_INDEX_TOKEN": "contract-knowledge-publisher"}
    agent_auth = {"Authorization": "Bearer " + settings["AGENT_SERVICE_TOKEN"], "X-Delegation-Token": token}
    index_auth = {"Authorization": "Bearer " + settings["AGENT_INDEX_TOKEN"]}
    kb_path = KNOWLEDGE.format(community=community, doc_id=doc_id)
    java_calls = set()

    def java(req):
        path, method = req.url.path, req.method.lower()
        java_calls.add(path)
        require(req.headers["X-Delegation-Token"] == token, "delegation was not forwarded")
        require(req.headers["Authorization"] == "Bearer " + settings["JAVA_SERVICE_TOKEN"], "wrong service identity")
        media = internal.media(path, method, 200)
        body = media["example"]
        now = datetime.now(ZoneInfo("Asia/Shanghai"))
        dates = {"serviceDate": now.date().isoformat(), "cutoffAt": (now + timedelta(hours=2)).isoformat()}
        if path == "/internal/tools/posts":
            require(req.url.params["mode"] == "current", "expected current resident posts")
            body = {**body, "items": [{**body["items"][0], "title": "闲置塑料杯可转让",
                                      "body": "有一套闲置塑料杯，邻居可来取。", "category": "idle",
                                      "state": "open", "createdAt": now.isoformat()}], "nextCursor": None}
        elif method == "post":
            supplied = json.loads(req.content)
            internal.validator(path, method, None).validate(supplied)
            require(bool(req.headers["Idempotency-Key"]), "draft has no idempotency key")
            body = {**body, **dates, "expiresAt": (now + timedelta(minutes=10)).isoformat()}
        else:
            body = {**body, "items": [{**entry, **dates} for entry in body["items"]]}
        internal.validator(path, method, 200).validate(body)
        return httpx.Response(200, json=body)

    transport = httpx.MockTransport(java)
    public_reply = public.validator(CHAT, "post", 200)
    kinds, events = set(), set()
    with patch.dict(os.environ, settings, clear=True), patch("agent_api.JavaTools", partial(JavaTools, transport=transport)), TestClient(create_app()) as client:
        def turn(expected, expected_event=None, **fields):
            request = {"communityId": community, "memberId": member, "conversationId": conversation,
                       "messageId": str(uuid4()), **fields}
            internal.validator(TURN, "post", None).validate(request)
            if "text" in fields:
                public.validator(CHAT, "post", None).validate({k: request[k] for k in ("conversationId", "messageId", "text")})
            response = client.post(TURN, json=request, headers=agent_auth)
            require(response.status_code == 200, f"unexpected HTTP {response.status_code}: {response.text}")
            reply = response.json()
            internal.validator(TURN, "post", 200).validate(reply)
            require(reply["kind"] == expected and reply.get("event") == expected_event, f"unexpected reply: {reply}")
            if expected_event:
                require(not public_reply.is_valid(reply), "public Swagger accepted an internal event")
                events.add(expected_event)
            public_reply.validate({k: v for k, v in reply.items() if k != "event"})
            kinds.add(expected)
            return reply

        def receipt(response, method, state):
            require(response.status_code == 200, response.text)
            internal.validator(KNOWLEDGE, method, 200).validate(response.json())
            require(response.json() == {"state": state, "version": 1}, "wrong index receipt")

        document = {"version": 1, "title": "取消预订", "sections": [
            {"section": "取消入口与操作", "text": "打开「我的订单」，选择本人已提交的预订，再点「取消订单」。"}]}
        internal.validator(KNOWLEDGE, "put", None).validate(document)
        receipt(client.put(kb_path, json=document, headers=index_auth), "put", "ready")
        turn("sources", "faq_answered", text="订单怎么取消")
        posts = turn("text", text="有没有人有闲置塑料杯")
        require(len(posts.get("postReferences", [])) == 1 and posts["postReferences"][0]["title"] == "闲置塑料杯可转让",
                "post reference was not preserved")
        turn("offers", text="可订什么餐食")
        turn("clarify", text="帮我订番茄牛腩饭")
        draft = turn("draft", text="晚餐两份")["draft"]
        turn("text", text="确认")
        turn("orders", event="order_result", draftId=draft["draftId"])
        receipt(client.delete(kb_path, params={"version": 1}, headers=index_auth), "delete", "withdrawn")
        turn("fallback", "faq_unanswered", text="订单怎么取消")
        request = {"communityId": community, "memberId": member, "conversationId": conversation,
                   "messageId": str(uuid4()), "text": "我的订单"}
        invalid_cases = [
            (401, client.post(TURN, json=request, headers={"Authorization": agent_auth["Authorization"]})),
            (403, client.post(TURN, json={**request, "memberId": str(uuid4())}, headers=agent_auth)),
            (422, client.post(TURN, json={**request, "event": "message"}, headers=agent_auth)),
        ]
        for status, rejected in invalid_cases:
            require(rejected.status_code == status, f"expected HTTP {status}, got {rejected.text}")
            internal.validator(TURN, "post", status).validate(rejected.json())
            public.validator(CHAT, "post", status).validate(rejected.json())
        require(len(kinds) == 7 and len(java_calls) == 4, "missing reply or business tool")
    return {"internal_http_reply_kinds": sorted(kinds), "java_tool_contracts": len(java_calls),
            "public_projections": len(kinds), "internal_only_events": sorted(events),
            "knowledge_receipts": ["ready", "withdrawn"], "error_statuses": [status for status, _ in invalid_cases]}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("openapi_dir", type=Path, nargs="?", default=MODULE.parent / "Requirement" / "openapi",
                        help="directory containing internal.yaml and public-admin.yaml")
    directory = parser.parse_args().openapi_dir
    with TemporaryDirectory() as work:
        result = check_suite(Contract(directory / "internal.yaml"), Contract(directory / "public-admin.yaml"), work)
    print(json.dumps(result, ensure_ascii=False, indent=2))
