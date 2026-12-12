package com.neighborhood.board.community;

import com.neighborhood.board.security.MemberPrincipal;
import org.springframework.jdbc.core.namedparam.MapSqlParameterSource;
import org.springframework.jdbc.core.namedparam.NamedParameterJdbcTemplate;
import org.springframework.stereotype.Repository;

import java.sql.Types;
import java.time.OffsetDateTime;
import java.util.Optional;
import java.util.UUID;

@Repository
public class SessionRepository {

    private final NamedParameterJdbcTemplate jdbc;

    public SessionRepository(NamedParameterJdbcTemplate jdbc) {
        this.jdbc = jdbc;
    }

    public void insert(UUID communityId, UUID identityId, UUID memberId, byte[] tokenHash,
                       OffsetDateTime issuedAt, OffsetDateTime expiresAt, String method) {
        var params = new MapSqlParameterSource()
                .addValue("communityId", communityId, Types.OTHER)
                .addValue("identityId", identityId, Types.OTHER)
                .addValue("memberId", memberId, Types.OTHER)
                .addValue("tokenHash", tokenHash, Types.BINARY)
                .addValue("method", method)
                .addValue("issuedAt", issuedAt, Types.TIMESTAMP_WITH_TIMEZONE)
                .addValue("expiresAt", expiresAt, Types.TIMESTAMP_WITH_TIMEZONE);
        jdbc.update("""
                INSERT INTO board.member_session
                    (community_id, identity_id, member_id, token_hash, issued_at, expires_at, auth_method)
                VALUES
                    (:communityId, :identityId, :memberId, :tokenHash, :issuedAt, :expiresAt, :method)
                """, params);
    }

    /**
     * 尚未申请的身份仅有小区会话，提交申请时原子地将其绑定到成员。
     */
    public Optional<MemberPrincipal> authenticate(byte[] tokenHash, OffsetDateTime now, boolean local) {
        var params = new MapSqlParameterSource()
                .addValue("tokenHash", tokenHash, Types.BINARY)
                .addValue("local", local)
                .addValue("now", now, Types.TIMESTAMP_WITH_TIMEZONE);
        var rows = jdbc.query("""
                SELECT m.id, s.id AS session_id, s.auth_method, s.community_id, s.identity_id, m.nickname, coalesce(m.status, 'new') AS status
                  FROM board.member_session s
                  LEFT JOIN board.member m
                    ON m.community_id = s.community_id
                   AND m.id = s.member_id
                   AND m.identity_id = s.identity_id
                 WHERE s.token_hash = :tokenHash
                   AND (:local OR NOT EXISTS (
                       SELECT 1 FROM board.wx_identity w WHERE w.id=s.identity_id AND w.app_id='demo-only'
                   ))
                   AND (s.member_id IS NULL OR m.id IS NOT NULL)
                   AND s.revoked_at IS NULL
                   AND s.expires_at > :now
                """, params, (rs, row) -> new MemberPrincipal(
                rs.getObject("id", UUID.class),
                rs.getObject("community_id", UUID.class),
                rs.getObject("identity_id", UUID.class),
                rs.getString("nickname"),
                rs.getString("status"), rs.getObject("session_id", UUID.class), rs.getString("auth_method")));
        return rows.stream().findFirst();
    }
}
