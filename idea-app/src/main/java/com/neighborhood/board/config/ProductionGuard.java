package com.neighborhood.board.config;

import org.springframework.beans.factory.annotation.Value;
import org.springframework.context.annotation.Profile;
import org.springframework.stereotype.Component;

@Component
@Profile("prod")
public class ProductionGuard {

    public ProductionGuard(
            @Value("${app.security.session-key:}") String sessionKey,
            @Value("${app.dev-session.enabled:false}") boolean devSession) {
        if (devSession) {
            throw new IllegalStateException("生产环境禁止演示身份");
        }
        if (sessionKey == null
                || sessionKey.isBlank()
                || sessionKey.length() < 16
                || "dev-only-not-for-production".equals(sessionKey)
                || "test-only-session-key-32b".equals(sessionKey)
                || "change-me".equals(sessionKey)) {
            throw new IllegalStateException("生产环境拒绝默认会话密钥");
        }
    }
}
