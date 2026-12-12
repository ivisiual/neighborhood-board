package com.neighborhood.board.chat;

import com.neighborhood.board.security.ApiException;
import org.springframework.stereotype.Component;
import tools.jackson.databind.JsonNode;
import tools.jackson.databind.json.JsonMapper;
import tools.jackson.databind.node.ArrayNode;
import tools.jackson.databind.node.ObjectNode;

import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.security.GeneralSecurityException;
import java.security.KeyFactory;
import java.security.Signature;
import java.security.interfaces.RSAPrivateCrtKey;
import java.security.interfaces.RSAPublicKey;
import java.security.spec.PKCS8EncodedKeySpec;
import java.security.spec.RSAPublicKeySpec;
import java.time.Instant;
import java.util.Base64;
import java.util.UUID;

/** RS256 delegation. Issue and verify with the wall clock, not the frozen business clock. */
@Component
public class DelegationTokens {

    private static final int SKEW_SECONDS = 60;

    private final AgentSettings settings;
    private final JsonMapper json;
    private volatile Keys keys;

    public DelegationTokens(AgentSettings settings, JsonMapper json) {
        this.settings = settings;
        this.json = json;
    }

    public String issue(UUID memberId, UUID communityId, UUID conversationId) {
        Keys loaded = load();
        long now = Instant.now().getEpochSecond();
        ObjectNode payload = json.createObjectNode();
        payload.put("iss", settings.issuer());
        ArrayNode audience = payload.putArray("aud");
        audience.add(settings.agentAudience());
        audience.add(settings.toolsAudience());
        payload.put("sub", memberId.toString());
        payload.put("communityId", communityId.toString());
        payload.put("conversationId", conversationId.toString());
        payload.put("scope", "actor.turn offers.read orders.self.read drafts.create posts.read");
        payload.put("iat", now);
        payload.put("nbf", now);
        payload.put("exp", now + settings.ttlSeconds());
        return sign(loaded.privateKey(), payload);
    }

    public DelegationActor verify(String token, String requiredScope) {
        if (token == null || token.isBlank()) {
            throw ApiException.status(401, "DELEGATION_REQUIRED", "凭据缺失、无效、过期或账号会话失效。");
        }
        if (token.length() > 8192 || token.chars().anyMatch(ch -> ch <= 32 || ch >= 127)) {
            throw invalid();
        }
        Keys loaded = load();
        String[] parts = token.split("\\.");
        if (parts.length != 3) {
            throw invalid();
        }
        try {
            JsonNode header = json.readTree(decode(parts[0]));
            if (!header.isObject() || !"RS256".equals(header.path("alg").asText())) {
                throw invalid();
            }
            Signature signature = Signature.getInstance("SHA256withRSA");
            signature.initVerify(loaded.publicKey());
            signature.update((parts[0] + "." + parts[1]).getBytes(StandardCharsets.US_ASCII));
            if (!signature.verify(decode(parts[2]))) {
                throw invalid();
            }
            JsonNode claims = json.readTree(decode(parts[1]));
            if (!claims.isObject() || !settings.issuer().equals(text(claims, "iss"))) {
                throw invalid();
            }
            if (!audienceContains(claims.get("aud"), settings.toolsAudience())) {
                throw invalid();
            }
            long now = Instant.now().getEpochSecond();
            long exp = integral(claims.get("exp"));
            long nbf = integral(claims.get("nbf"));
            long iat = integral(claims.get("iat"));
            if (exp <= now - SKEW_SECONDS || nbf > now + SKEW_SECONDS || iat > now + SKEW_SECONDS) {
                throw invalid();
            }
            if (!scopeContains(claims.get("scope"), requiredScope)) {
                throw ApiException.forbidden("FORBIDDEN", "缺少所需权限");
            }
            UUID memberId = uuid(text(claims, "sub"));
            UUID communityId = uuid(text(claims, "communityId"));
            UUID conversationId = uuid(text(claims, "conversationId"));
            return new DelegationActor(memberId, communityId, conversationId);
        } catch (ApiException ex) {
            throw ex;
        } catch (RuntimeException | GeneralSecurityException ex) {
            throw invalid();
        }
    }

    private String sign(RSAPrivateCrtKey privateKey, ObjectNode payload) {
        try {
            String header = encode("{\"alg\":\"RS256\",\"typ\":\"JWT\"}".getBytes(StandardCharsets.UTF_8));
            String body = encode(json.writeValueAsBytes(payload));
            Signature signature = Signature.getInstance("SHA256withRSA");
            signature.initSign(privateKey);
            signature.update((header + "." + body).getBytes(StandardCharsets.US_ASCII));
            return header + "." + body + "." + encode(signature.sign());
        } catch (GeneralSecurityException ex) {
            throw new IllegalStateException("无法签发委托", ex);
        }
    }

    private Keys load() {
        Keys cached = keys;
        if (cached != null) {
            return cached;
        }
        if (!settings.javaToolsReady() && settings.privateKeyFile().isBlank()) {
            throw ApiException.status(503, "SERVICE_UNAVAILABLE", "依赖暂时不可用。");
        }
        synchronized (this) {
            if (keys != null) {
                return keys;
            }
            try {
                String pem = Files.readString(Path.of(settings.privateKeyFile()));
                String body = pem.replace("-----BEGIN PRIVATE KEY-----", "")
                        .replace("-----END PRIVATE KEY-----", "")
                        .replaceAll("\\s", "");
                byte[] der = Base64.getDecoder().decode(body);
                var privateKey = (RSAPrivateCrtKey) KeyFactory.getInstance("RSA")
                        .generatePrivate(new PKCS8EncodedKeySpec(der));
                if (privateKey.getModulus().bitLength() < 2048) {
                    throw new IllegalStateException("RSA key is shorter than 2048 bits");
                }
                RSAPublicKey publicKey = (RSAPublicKey) KeyFactory.getInstance("RSA")
                        .generatePublic(new RSAPublicKeySpec(privateKey.getModulus(), privateKey.getPublicExponent()));
                keys = new Keys(privateKey, publicKey);
                return keys;
            } catch (Exception ex) {
                throw ApiException.status(503, "SERVICE_UNAVAILABLE", "依赖暂时不可用。");
            }
        }
    }

    private static boolean audienceContains(JsonNode aud, String expected) {
        if (aud == null) {
            return false;
        }
        if (aud.isTextual()) {
            return expected.equals(aud.asText());
        }
        if (!aud.isArray()) {
            return false;
        }
        for (JsonNode item : aud) {
            if (item.isTextual() && expected.equals(item.asText())) {
                return true;
            }
        }
        return false;
    }

    private static boolean scopeContains(JsonNode scope, String required) {
        if (scope == null || required == null || required.isBlank()) {
            return false;
        }
        if (scope.isTextual()) {
            for (String item : scope.asText().split("\\s+")) {
                if (required.equals(item)) {
                    return true;
                }
            }
            return false;
        }
        if (!scope.isArray()) {
            return false;
        }
        for (JsonNode item : scope) {
            if (item.isTextual() && required.equals(item.asText())) {
                return true;
            }
        }
        return false;
    }

    private static String text(JsonNode claims, String name) {
        JsonNode node = claims.get(name);
        if (node == null || !node.isTextual() || node.asText().isBlank()) {
            throw invalid();
        }
        return node.asText();
    }

    private static long integral(JsonNode node) {
        if (node == null || !node.isIntegralNumber()) {
            throw invalid();
        }
        return node.longValue();
    }

    private static UUID uuid(String value) {
        try {
            UUID parsed = UUID.fromString(value);
            if (!parsed.toString().equalsIgnoreCase(value)) {
                throw invalid();
            }
            return parsed;
        } catch (IllegalArgumentException ex) {
            throw invalid();
        }
    }

    private static ApiException invalid() {
        return ApiException.status(401, "INVALID_DELEGATION", "凭据缺失、无效、过期或账号会话失效。");
    }

    private static byte[] decode(String value) {
        return Base64.getUrlDecoder().decode(value);
    }

    private static String encode(byte[] value) {
        return Base64.getUrlEncoder().withoutPadding().encodeToString(value);
    }

    private record Keys(RSAPrivateCrtKey privateKey, RSAPublicKey publicKey) {
    }
}
