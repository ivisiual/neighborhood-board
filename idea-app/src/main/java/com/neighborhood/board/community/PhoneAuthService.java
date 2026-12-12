package com.neighborhood.board.community;

import com.neighborhood.board.api.SessionResponse;
import com.neighborhood.board.security.ApiException;
import com.neighborhood.board.security.MemberPrincipal;
import com.neighborhood.board.security.TokenHasher;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.security.crypto.password.PasswordEncoder;
import org.springframework.stereotype.Service;
import org.springframework.transaction.support.TransactionTemplate;

import java.time.Clock;
import java.time.OffsetDateTime;
import java.util.UUID;

@Service
public class PhoneAuthService {
    private final JdbcTemplate db;
    private final TransactionTemplate tx;
    private final WechatMembershipRepository members;
    private final MemberSessionIssuer sessions;
    private final PasswordEncoder encoder;
    private final TokenHasher hasher;
    private final PhoneAuthRate rate;
    private final Clock clock;
    private final String dummyHash;

    public PhoneAuthService(JdbcTemplate db, TransactionTemplate tx, WechatMembershipRepository members,
                            MemberSessionIssuer sessions, PasswordEncoder encoder, TokenHasher hasher,
                            PhoneAuthRate rate, Clock clock) {
        this.db = db;
        this.tx = tx;
        this.members = members;
        this.sessions = sessions;
        this.encoder = encoder;
        this.hasher = hasher;
        this.rate = rate;
        this.clock = clock;
        this.dummyHash = encoder.encode(hasher.newToken());
    }

    static boolean validPassword(String password) {
        return password != null && password.matches("[!-~]{8,32}");
    }

    private record Account(UUID community, UUID identity, UUID member, String hash, boolean demo) {
        @Override public String toString() { return "[redacted]"; }
    }

    public SessionResponse login(String phone, String password, String communityCode, String peer, boolean demoAllowed) {
        if (!phone.matches("1[3-9][0-9]{9}") || communityCode.isBlank() || communityCode.length() > 48 || communityCode.indexOf(0) >= 0
                || !validPassword(password)) throw ApiException.validation();
        rate.count(hasher.hash("phone-ip\n" + peer), 60);
        rate.count(hasher.hash("phone-login\n" + phone), 8);
        byte[] lookup = hasher.phone(phone);
        Account account = db.query("""
                SELECT c.id AS community, m.identity_id, m.id AS member, p.password_hash, p.is_demo
                FROM board.phone_credential p
                JOIN board.wx_identity w ON w.id=p.identity_id AND (w.app_id='demo-only')=p.is_demo
                JOIN board.member m ON m.identity_id=p.identity_id
                JOIN board.community c ON c.id=m.community_id
                WHERE p.phone_hmac=? AND c.code=? AND (NOT p.is_demo OR (? AND c.code='D001'))
                """, (rs, i) -> new Account(rs.getObject("community", UUID.class),
                rs.getObject("identity_id", UUID.class), rs.getObject("member", UUID.class),
                rs.getString("password_hash"), rs.getBoolean("is_demo")), lookup, communityCode, demoAllowed)
                .stream().findFirst().orElse(null);
        if (!encoder.matches(password, account == null ? dummyHash : account.hash()) || account == null) {
            throw ApiException.unauthorized();
        }
        return tx.execute(status -> {
            // Serialize with WeChat login and password rotation. Never issue from a stale BCrypt check.
            members.lockIdentity(account.identity());
            if (!Boolean.TRUE.equals(db.queryForObject("""
                    SELECT EXISTS (SELECT 1 FROM board.phone_credential
                    WHERE identity_id=? AND phone_hmac=? AND password_hash=? AND is_demo=?)
                    """, Boolean.class, account.identity(), lookup, account.hash(), account.demo()))) {
                throw ApiException.unauthorized();
            }
            var member = members.membership(account.community(), account.identity()).orElseThrow(ApiException::unauthorized);
            if (!account.member().equals(member.memberId())) throw ApiException.unauthorized();
            return sessions.issue(account.community(), account.identity(), member.memberId(),
                    account.demo() ? "phone_demo" : "phone");
        });
    }

    public void logout(MemberPrincipal user) {
        if (db.update("""
                UPDATE board.member_session SET revoked_at=?
                WHERE id=? AND identity_id=? AND revoked_at IS NULL
                """, OffsetDateTime.now(clock), user.sessionId(), user.identityId()) != 1) {
            throw ApiException.unauthorized();
        }
    }

    public void change(MemberPrincipal user, String current, String next) {
        if (!"phone".equals(user.authMethod()) && !"phone_demo".equals(user.authMethod())) {
            throw ApiException.forbidden("PHONE_LOGIN_REQUIRED", "请使用手机号登录后修改密码。");
        }
        if (!validPassword(next) || current.equals(next)) throw ApiException.validation();
        rate.count(hasher.hash("phone-password\n" + user.identityId()), 8);
        tx.executeWithoutResult(status -> {
            members.lockIdentity(user.identityId());
            OffsetDateTime now = OffsetDateTime.now(clock);
            String hash = db.queryForList("""
                    SELECT p.password_hash FROM board.member_session s
                    JOIN board.phone_credential p ON p.identity_id=s.identity_id
                    WHERE s.id=? AND s.identity_id=? AND s.auth_method=? AND p.is_demo=?
                      AND s.revoked_at IS NULL AND s.expires_at>? FOR UPDATE OF s,p
                    """, String.class, user.sessionId(), user.identityId(), user.authMethod(),
                    "phone_demo".equals(user.authMethod()), now).stream().findFirst().orElseThrow(ApiException::unauthorized);
            if (!validPassword(current) || !encoder.matches(current, hash)) {
                throw ApiException.status(422, "CURRENT_PASSWORD_INVALID", "当前密码不正确。");
            }
            db.update("UPDATE board.phone_credential SET password_hash=?,changed_at=? WHERE identity_id=?",
                    encoder.encode(next), now, user.identityId());
            db.update("UPDATE board.member_session SET revoked_at=? WHERE identity_id=? AND revoked_at IS NULL",
                    now, user.identityId());
        });
    }
}
