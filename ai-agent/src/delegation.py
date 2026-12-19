"""Verify Java-issued, actor-scoped delegation before a turn may use any skill."""

import os
from pathlib import Path

import jwt
from cryptography.hazmat.primitives.asymmetric.rsa import RSAPublicKey
from cryptography.hazmat.primitives.serialization import load_pem_public_key

from turn_store import TurnConflict


# Java 先核实住户登录，再签发本轮委托。这里读取公钥核验委托，后续工具仍需由 Java 核查访问范围。
class DelegationVerifier:
    def __init__(self, public_key, issuer, audience):
        # 启动时检查密钥类型及配置。issuer 是签发方，audience 指令牌发给谁，两者要与 Java 端约定一致。
        if not isinstance(public_key, RSAPublicKey) or public_key.key_size < 2048:
            raise ValueError("Java delegation requires an RSA public key of at least 2048 bits")
        if not issuer or not audience:
            raise ValueError("Configure the Java issuer and Agent audience")
        self._key = public_key
        self._issuer = issuer
        self._audience = audience

    # 类方法通过 cls 构造实例。配置保存的是公钥文件路径，验证时不需要把签发私钥交给 Agent。
    @classmethod
    def from_env(cls):
        filename = os.environ["JAVA_DELEGATION_PUBLIC_KEY_FILE"]
        key = load_pem_public_key(Path(filename).read_bytes())
        return cls(key, os.getenv("JAVA_DELEGATION_ISSUER"), os.getenv("AGENT_DELEGATION_AUDIENCE"))

    # 验证顺序很重要。先确认令牌本身可信，再将其中的住户、小区和会话与这次请求逐一比对。
    def verify(self, token, community, member, conversation):
        if not token:
            raise TurnConflict(401, "DELEGATION_REQUIRED")
        if not isinstance(token, str) or len(token) > 8192:
            raise TurnConflict(401, "INVALID_DELEGATION")
        try:
            # 由 JWT 库按固定算法和已配置的公钥验证。require 明确列出必须存在的声明，exp 是过期时间。
            claims = jwt.decode(
                token, self._key, algorithms=["RS256"],
                issuer=self._issuer, audience=self._audience,
                options={
                    "require": ["iss", "aud", "exp", "sub", "communityId", "conversationId", "scope"],
                    "verify_iat": True, "verify_nbf": True, "verify_exp": True,
                },
            )
            # 对存在的时间字段再核对原始类型，避免把布尔值或数字字符串当成时间戳。
            if any(type(claims[name]) not in (int, float) for name in ("exp", "nbf", "iat") if name in claims):
                raise ValueError("NumericDate required")
            # 兼容空格分隔的权限串和字符串列表。转换之后按独立权限名称比较，避免只匹配到一段子串。
            scopes = claims["scope"]
            if isinstance(scopes, str):
                scopes = scopes.split()
            if not isinstance(scopes, list) or not all(isinstance(value, str) for value in scopes):
                raise ValueError("Invalid scope encoding")
            if not all(isinstance(claims[name], str) for name in ("sub", "communityId", "conversationId")):
                raise ValueError("Invalid actor claims")
        # 缺失或无效的委托返回 401。统一报错只带错误码，不向调用方复述令牌内容。
        except (jwt.InvalidTokenError, ValueError, TypeError, OverflowError):
            raise TurnConflict(401, "INVALID_DELEGATION") from None
        # 签名有效还要有 actor.turn，且 sub、communityId、conversationId 全部匹配，范围不符返回 403。
        if ("actor.turn" not in scopes or claims["sub"] != member or claims["communityId"] != community
                or claims["conversationId"] != conversation):
            raise TurnConflict(403, "FORBIDDEN")
