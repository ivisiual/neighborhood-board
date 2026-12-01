"""Verify Java-issued, actor-scoped delegation before a turn may use any skill."""

import os
from pathlib import Path

import jwt
from cryptography.hazmat.primitives.asymmetric.rsa import RSAPublicKey
from cryptography.hazmat.primitives.serialization import load_pem_public_key

from turn_store import TurnConflict


class DelegationVerifier:
    def __init__(self, public_key, issuer, audience):
        if not isinstance(public_key, RSAPublicKey) or public_key.key_size < 2048:
            raise ValueError("Java delegation requires an RSA public key of at least 2048 bits")
        if not issuer or not audience:
            raise ValueError("Configure the Java issuer and Agent audience")
        self._key = public_key
        self._issuer = issuer
        self._audience = audience

    @classmethod
    def from_env(cls):
        filename = os.environ["JAVA_DELEGATION_PUBLIC_KEY_FILE"]
        key = load_pem_public_key(Path(filename).read_bytes())
        return cls(key, os.getenv("JAVA_DELEGATION_ISSUER"), os.getenv("AGENT_DELEGATION_AUDIENCE"))

    def verify(self, token, community, member, conversation):
        if not token:
            raise TurnConflict(401, "DELEGATION_REQUIRED")
        if not isinstance(token, str) or len(token) > 8192:
            raise TurnConflict(401, "INVALID_DELEGATION")
        try:
            claims = jwt.decode(
                token, self._key, algorithms=["RS256"],
                issuer=self._issuer, audience=self._audience,
                options={
                    "require": ["iss", "aud", "exp", "sub", "communityId", "conversationId", "scope"],
                    "verify_iat": True, "verify_nbf": True, "verify_exp": True,
                },
            )
            if any(type(claims[name]) not in (int, float) for name in ("exp", "nbf", "iat") if name in claims):
                raise ValueError("NumericDate required")
            scopes = claims["scope"]
            if isinstance(scopes, str):
                scopes = scopes.split()
            if not isinstance(scopes, list) or not all(isinstance(value, str) for value in scopes):
                raise ValueError("Invalid scope encoding")
            if not all(isinstance(claims[name], str) for name in ("sub", "communityId", "conversationId")):
                raise ValueError("Invalid actor claims")
        except (jwt.InvalidTokenError, ValueError, TypeError, OverflowError):
            raise TurnConflict(401, "INVALID_DELEGATION") from None
        if ("actor.turn" not in scopes or claims["sub"] != member or claims["communityId"] != community
                or claims["conversationId"] != conversation):
            raise TurnConflict(403, "FORBIDDEN")
