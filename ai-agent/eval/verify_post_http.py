"""Exercise four positive resident turns over FastAPI with an isolated, signed Java-tool fixture."""
import json
import os
import sys
from datetime import date, datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from uuid import NAMESPACE_DNS, uuid5
from zoneinfo import ZoneInfo

import httpx
import jwt
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.testclient import TestClient

MODULE = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(MODULE / "src"), str(MODULE / "tests")]

from agent_api import TurnContext, create_app
from agenttools import JavaTools
from test_delegation import delegation_settings, issue_test_token


def fixture_id(name):
    return str(uuid5(NAMESPACE_DNS, "neighbor-post-fixture.invalid:" + name))


def main():
    fixture = json.loads((MODULE / "profiles/meal_ordering/eval/post_retrieval.json").read_text(encoding="utf-8"))
    today = date.fromisoformat(fixture["today"])
    rows = {fixture_id(p["postId"]): {**p, "postId": fixture_id(p["postId"])} for p in fixture["posts"]}
    cases = {c["question"]: set(map(fixture_id, c["relevant"])) for c in fixture["cases"]}
    questions = ("今天想减肥", "过去十天有没有人卖过猪脚饭", "有没有人有闲置塑料杯", "最近有人转租吗")
    signing_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    community, member = fixture_id("community"), fixture_id("resident")
    observed = []

    def java_peer(request):
        assert request.method == "GET" and request.url.path == "/internal/tools/posts"
        assert request.headers["Authorization"] == "Bearer fixture-java-service"
        claims = jwt.decode(request.headers["X-Delegation-Token"], signing_key.public_key(),
                            algorithms=["RS256"], audience="unit-java-tools", issuer="unit-java")
        assert claims["communityId"] == community and claims["sub"] == member
        assert "posts.read" in claims["scope"].split()
        params = request.url.params
        assert params["mode"] in ("current", "history") and params["limit"] == "100"
        candidates = []
        for post in rows.values():
            published = datetime.fromisoformat(post["createdAt"]).astimezone(ZoneInfo("Asia/Shanghai")).date()
            if post["state"] == "hidden" or (params["mode"] == "current" and post["state"] != "open"):
                continue
            if published > today or (params.get("sinceDate") and published < date.fromisoformat(params["sinceDate"])):
                continue
            candidates.append(post)
        observed.append(dict(params))
        return httpx.Response(200, json={"items": candidates, "nextCursor": None})

    class FixtureTools(JavaTools):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs, transport=httpx.MockTransport(java_peer))

    results = []
    with TemporaryDirectory() as tmp:
        env = {"AGENT_MODE": "java", "AGENT_DATA_DIR": tmp, "LLM_PROVIDER": "mock",
               "JAVA_BASE_URL": "https://java-fixture.invalid", "AGENT_SERVICE_TOKEN": "fixture-agent-service",
               "JAVA_SERVICE_TOKEN": "fixture-java-service", **delegation_settings(tmp, signing_key)}
        with patch.dict(os.environ, env, clear=True), patch("agent_api.JavaTools", FixtureTools), \
                patch.object(TurnContext, "today", lambda _: today, create=True), TestClient(create_app()) as client:
            for question in questions:
                observed.clear()
                chat = fixture_id("chat-" + question)
                token = issue_test_token(signing_key, member, community, chat, scope="actor.turn posts.read")
                response_headers = {"Authorization": "Bearer fixture-agent-service", "X-Delegation-Token": token}
                request = {"communityId": community, "memberId": member, "conversationId": chat,
                           "messageId": fixture_id("turn-" + question), "text": question}
                r = client.post("/internal/v1/turns", headers=response_headers, json=request)
                assert r.status_code == 200, (question, r.status_code)
                reply = r.json()
                assert reply["kind"] == "text" and reply["citations"] == [] and "event" not in reply
                actual = reply.get("postReferences", [])
                assert {ref["postId"] for ref in actual} == cases[question], (question, actual)
                assert len(actual) == len(cases[question]) and len(observed) == 1
                evidence = []
                for ref in actual:
                    row = rows[ref["postId"]]
                    assert set(ref) == {"postId", "title", "createdAt", "quote"}
                    assert ref["createdAt"] == row["createdAt"] and ref["title"] == row["title"]
                    assert ref["quote"] and (ref["quote"] in row["body"] or ref["quote"] in row["title"])
                    evidence.append({k: ref[k] for k in ("title", "createdAt", "quote")})
                results.append({"question": question, "scope": observed[0], "http": r.status_code,
                                "evidence": evidence, "faqEvent": None})
    print(json.dumps({"mode": "synthetic posts; FastAPI TestClient + signed Java MockTransport; offline",
                      "today": str(today), "corpusSize": len(rows), "passed": len(results), "cases": results},
                     ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
