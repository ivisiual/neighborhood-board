import os
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

import jwt
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from delegation import DelegationVerifier
from turn_store import TurnConflict


def delegation_settings(directory, private_key):
    key_file = Path(directory) / "test-java-public.pem"
    key_file.write_bytes(private_key.public_key().public_bytes(
        serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo))
    return {"JAVA_DELEGATION_PUBLIC_KEY_FILE": str(key_file), "JAVA_DELEGATION_ISSUER": "unit-java",
            "AGENT_DELEGATION_AUDIENCE": "unit-agent"}


def issue_test_token(private_key, subject, community, conversation, **overrides):
    now = int(time.time())
    claims = {"sub": subject, "communityId": community, "conversationId": conversation,
              "iss": "unit-java", "aud": ["unit-agent", "unit-java-tools"],
              "scope": "actor.turn offers.read orders.self.read drafts.create posts.read",
              "iat": now, "exp": now + 90, **overrides}
    return jwt.encode(claims, private_key, algorithm="RS256")


class DelegationTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        cls.other_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        with patch.dict(os.environ, delegation_settings(tmp.name, self.key)):
            self.verifier = DelegationVerifier.from_env()

    def token(self, **overrides):
        return issue_test_token(self.key, "m", "c", "thread", **overrides)

    def verify(self, token, community="c", member="m", conversation="thread"):
        self.verifier.verify(token, community, member, conversation)

    def assert_denied(self, status, token, **kwargs):
        with self.assertRaises(TurnConflict) as caught:
            self.verify(token, **kwargs)
        self.assertEqual(caught.exception.status, status)

    def test_accepts_valid_scoped_token(self):
        self.verify(self.token())
        self.verify(self.token(scope=["offers.read", "actor.turn"]))

    def test_rejects_missing_invalid_or_expired_token(self):
        for token in (None, "malformed", self.token(exp=int(time.time())-60),
                      self.token(nbf=int(time.time())+60), self.token(iat=int(time.time())+60),
                      self.token(iss="other"), self.token(aud=["not-this-service"]), self.token(scope=42),
                      issue_test_token(self.other_key, "m", "c", "thread")):
            self.assert_denied(401, token)

    def test_rejects_wrong_subject_community_conversation_or_scope(self):
        self.assert_denied(403, self.token(), member="other")
        self.assert_denied(403, self.token(), community="other")
        self.assert_denied(403, self.token(), conversation="other")
        self.assert_denied(403, self.token(scope="actor.turns offers.read"))

    def test_missing_required_claims_are_rejected(self):
        self.assert_denied(401, jwt.encode({"sub": "m"}, self.key, algorithm="RS256"))

    def test_java_http_rejects_mismatched_actor_before_rule_retrieval(self):
        from uuid import UUID
        from fastapi.testclient import TestClient
        from agent_api import create_app
        community, member, conversation, message = [str(UUID(int=n)) for n in range(101, 105)]
        with tempfile.TemporaryDirectory() as tmp:
            settings = {**delegation_settings(tmp, self.key), "AGENT_MODE": "java", "AGENT_DATA_DIR": tmp,
                        "LLM_PROVIDER": "mock", "JAVA_BASE_URL": "http://127.0.0.1:8080",
                        "AGENT_SERVICE_TOKEN": "test-agent-service-only", "JAVA_SERVICE_TOKEN": "test-java-tools-only"}
            with patch.dict(os.environ, settings, clear=True), TestClient(create_app()) as client:
                token = issue_test_token(self.key, str(UUID(int=999)), community, conversation)
                with patch("agent_api.TurnContext.search_rules") as search:
                    response = client.post("/internal/v1/turns", json={"communityId": community, "memberId": member,
                        "conversationId": conversation, "messageId": message, "text": "怎么取消订单？"},
                        headers={"Authorization": "Bearer test-agent-service-only", "X-Delegation-Token": token})
                self.assertEqual((response.status_code, response.json()["code"]), (403, "FORBIDDEN"))
                search.assert_not_called()
