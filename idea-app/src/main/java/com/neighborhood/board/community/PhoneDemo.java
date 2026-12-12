package com.neighborhood.board.community;

import com.neighborhood.board.security.TokenHasher;
import jakarta.servlet.http.HttpServletRequest;
import org.springframework.boot.ApplicationArguments;
import org.springframework.boot.ApplicationRunner;
import org.springframework.core.env.Environment;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.security.crypto.password.PasswordEncoder;
import org.springframework.stereotype.Component;
import org.springframework.transaction.annotation.Transactional;

import java.util.Collections;
import java.util.List;
import java.util.Locale;
import java.util.UUID;

@Component
public class PhoneDemo implements ApplicationRunner {
    private final JdbcTemplate db;
    private final TokenHasher hasher;
    private final PasswordEncoder encoder;
    private final Environment environment;
    private final boolean enabled;

    public PhoneDemo(JdbcTemplate db, TokenHasher hasher, PasswordEncoder encoder, Environment environment) {
        this.db = db;
        this.hasher = hasher;
        this.encoder = encoder;
        this.environment = environment;
        this.enabled = environment.getProperty("app.phone.demo.enabled", Boolean.class, false);
        if (enabled && !List.of(environment.getActiveProfiles()).equals(List.of("dev"))) {
            throw new IllegalStateException("演示手机号只允许在单独的 dev 环境启用");
        }
    }

    public boolean allowed(HttpServletRequest request) {
        return enabled && direct(request);
    }

    public static boolean direct(HttpServletRequest request) {
        String address = request.getRemoteAddr();
        if (!"127.0.0.1".equals(address) && !"::1".equals(address) && !"0:0:0:0:0:0:0:1".equals(address)) return false;
        return Collections.list(request.getHeaderNames()).stream().map(h -> h.toLowerCase(Locale.ROOT))
                .noneMatch(h -> h.equals("forwarded") || h.startsWith("x-forwarded") || h.equals("x-real-ip")
                        || h.equals("via") || h.equals("cf-connecting-ip"));
    }

    @Override
    @Transactional
    public void run(ApplicationArguments args) {
        if (!enabled) return;
        if (!"none".equalsIgnoreCase(environment.getProperty("server.forward-headers-strategy", "none"))) {
            throw new IllegalStateException("演示手机号禁止启用代理请求头改写");
        }
        if (!Boolean.TRUE.equals(db.queryForObject(
                "SELECT inet_server_addr() IN (inet '127.0.0.1', inet '::1')", Boolean.class))) {
            throw new IllegalStateException("演示手机号仅可写入本机数据库");
        }
        var ids = List.of(DevSessionService.APPROVED, DevSessionService.SELLER,
                DevSessionService.PENDING, DevSessionService.REVOKED);
        for (int i = 0; i < ids.size(); i++) {
            byte[] phone = hasher.phone("1390000100" + (i + 1));
            var identity = db.queryForList("""
                    SELECT w.id FROM board.member m
                    JOIN board.community c ON c.id=m.community_id AND c.code='D001'
                    JOIN board.wx_identity w ON w.id=m.identity_id AND w.app_id='demo-only'
                    WHERE m.id=? AND w.id=?
                    """, UUID.class, ids.get(i), UUID.fromString("00000000-0000-4000-8000-00000000050" + (i+1)));
            if (identity.size() != 1) throw new IllegalStateException("缺少 D001 合成住户，未补种手机号");
            UUID id = identity.get(0);
            if (matches(id, phone)) continue;
            String secret = environment.getProperty("APP_PHONE_DEMO_PASSWORD");
            if (!PhoneAuthService.validPassword(secret)) {
                throw new IllegalStateException("首次补种或凭据缺失，需要有效的 APP_PHONE_DEMO_PASSWORD");
            }
            db.update("""
                    INSERT INTO board.phone_credential (identity_id,phone_hmac,password_hash,is_demo)
                    VALUES (?,?,?,true) ON CONFLICT DO NOTHING
                    """, id, phone, encoder.encode(secret));
            if (!matches(id, phone)) {
                throw new IllegalStateException("演示手机号与原有身份冲突，未更改原凭据");
            }
        }
    }

    private boolean matches(UUID id, byte[] phone) {
        return Boolean.TRUE.equals(db.queryForObject("""
                SELECT EXISTS (SELECT 1 FROM board.phone_credential
                               WHERE identity_id=? AND phone_hmac=? AND is_demo)
                """, Boolean.class, id, phone));
    }
}
