package com.neighborhood.board.security;

import org.springframework.beans.factory.annotation.Value;
import org.springframework.stereotype.Component;

import javax.crypto.Mac;
import javax.crypto.spec.SecretKeySpec;
import java.nio.charset.StandardCharsets;
import java.security.GeneralSecurityException;
import java.security.SecureRandom;
import java.util.Base64;
import java.util.HexFormat;
import java.util.UUID;

@Component
public class TokenHasher {

    private final byte[] key;
    private final SecureRandom random = new SecureRandom();

    public TokenHasher(@Value("${app.security.session-key:}") String sessionKey) {
        if (sessionKey == null || sessionKey.isBlank()) {
            throw new IllegalStateException("缺少 app.security.session-key");
        }
        this.key = sessionKey.getBytes(StandardCharsets.UTF_8);
    }

    public String newToken() {
        byte[] raw = new byte[32];
        random.nextBytes(raw);
        return Base64.getUrlEncoder().withoutPadding().encodeToString(raw);
    }

    public byte[] hash(String token) {
        return mac(token);
    }

    /** 小区内成员的不可逆替代标识，只进入业务事件。 */
    public String actorKey(UUID communityId, UUID memberId) {
        return HexFormat.of().formatHex(mac(communityId + "/" + memberId));
    }

    /** 由当前 Cookie 派生 CSRF，登录轮换 Cookie 后必须重新读取。 */
    public String csrfToken(String cookieValue) {
        return Base64.getUrlEncoder().withoutPadding().encodeToString(mac("admin-csrf\n" + cookieValue));
    }

    public byte[] sha256(String value) {
        try {
            return java.security.MessageDigest.getInstance("SHA-256").digest(value.getBytes(StandardCharsets.UTF_8));
        } catch (java.security.NoSuchAlgorithmException ex) {
            throw new IllegalStateException(ex);
        }
    }

    private byte[] mac(String message) {
        try {
            Mac mac = Mac.getInstance("HmacSHA256");
            mac.init(new SecretKeySpec(key, "HmacSHA256"));
            return mac.doFinal(message.getBytes(StandardCharsets.UTF_8));
        } catch (GeneralSecurityException ex) {
            throw new IllegalStateException("无法计算会话散列", ex);
        }
    }
}
