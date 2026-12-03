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
                       OffsetDateTime issuedAt, OffsetDateTime expiresAt) {
        var params = new MapSqlParameterSource()
                .addValue("communityId", communityId, Types.OTHER)
                .addValue("identityId", identityId, Types.OTHER)
                .addValue("memberId", memberId, Types.OTHER)
                .addValue("tokenHash", tokenHash, Types.BINARY)
                .addValue("issuedAt", issuedAt, Types.TIMESTAMP_WITH_TIMEZONE)
                .addValue("expiresAt", expiresAt, Types.TIMESTAMP_WITH_TIMEZONE);
        jdbc.update("""
                INSERT INTO board.member_session
                    (community_id, identity_id, member_id, token_hash, issued_at, expires_at)
                VALUES
                    (:communityId, :identityId, :memberId, :tokenHash, :issuedAt, :expiresAt)
                """, params);
    }

    /**
     * 用三列外键核对小区、成员和微信身份，并读取此刻的审核状态。
     */
    public Optional<MemberPrincipal> authenticate(byte[] tokenHash, OffsetDateTime now) {
        var params = new MapSqlParameterSource()
                .addValue("tokenHash", tokenHash, Types.BINARY)
                .addValue("now", now, Types.TIMESTAMP_WITH_TIMEZONE);
        var rows = jdbc.query("""
                SELECT m.id, m.community_id, m.identity_id, m.nickname, m.status
                  FROM board.member_session s
                  JOIN board.member m
                    ON m.community_id = s.community_id
                   AND m.id = s.member_id
                   AND m.identity_id = s.identity_id
                 WHERE s.token_hash = :tokenHash
                   AND s.revoked_at IS NULL
                   AND s.expires_at > :now
                """, params, (rs, row) -> new MemberPrincipal(
                rs.getObject("id", UUID.class),
                rs.getObject("community_id", UUID.class),
                rs.getObject("identity_id", UUID.class),
                rs.getString("nickname"),
                rs.getString("status")));
        return rows.stream().findFirst();
    }
}
