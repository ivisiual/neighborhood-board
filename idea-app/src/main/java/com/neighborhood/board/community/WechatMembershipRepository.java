package com.neighborhood.board.community;

import com.neighborhood.board.security.ApiException;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Repository;

import java.time.OffsetDateTime;
import java.util.Optional;
import java.util.UUID;

@Repository
class WechatMembershipRepository {
    private final JdbcTemplate jdbc;

    WechatMembershipRepository(JdbcTemplate jdbc) {
        this.jdbc = jdbc;
    }

    UUID community(String code) {
        return jdbc.queryForList("SELECT id FROM board.community WHERE code=?", UUID.class, code)
                .stream().findFirst().orElseThrow(ApiException::validation);
    }

    UUID identityForLogin(String appId, String fingerprint) {
        jdbc.update("INSERT INTO board.wx_identity(app_id,openid_hmac) VALUES (?,?) ON CONFLICT (app_id,openid_hmac) DO NOTHING",
                appId, fingerprint);
        // Serialize session issuance with linking pre-application sessions, including concurrent first logins.
        return jdbc.queryForObject("SELECT id FROM board.wx_identity WHERE app_id=? AND openid_hmac=? FOR UPDATE",
                UUID.class, appId, fingerprint);
    }

    void lockIdentity(UUID identity) {
        jdbc.queryForObject("SELECT id FROM board.wx_identity WHERE id=? FOR UPDATE", UUID.class, identity);
    }

    Optional<MemberRow> membership(UUID community, UUID identity) {
        return jdbc.query("""
                SELECT id, nickname, status FROM board.member
                 WHERE community_id=? AND identity_id=? FOR UPDATE
                """, (rs, i) -> new MemberRow(rs.getObject("id", UUID.class), community, identity,
                rs.getString("nickname"), rs.getString("status")), community, identity).stream().findFirst();
    }

    UUID firstApplication(UUID community, UUID identity, String nickname, String building, String source, OffsetDateTime at) {
        UUID member = jdbc.queryForObject("""
                INSERT INTO board.member(community_id,identity_id,nickname,building,source,status,created_at)
                VALUES (?,?,?,?,?,'pending',?) RETURNING id
                """, UUID.class, community, identity, nickname, building, source, at);
        jdbc.update("""
                UPDATE board.member_session SET member_id=?
                 WHERE community_id=? AND identity_id=? AND member_id IS NULL AND revoked_at IS NULL AND expires_at>?
                """, member, community, identity, at);
        return member;
    }

    void reapply(MemberRow member, String nickname, String building, String source) {
        jdbc.update("""
                UPDATE board.member SET nickname=?,building=?,source=?,status='pending',reviewed_at=NULL,
                                        review_reason=NULL,version=version+1
                 WHERE community_id=? AND identity_id=? AND id=? AND status='rejected'
                """, nickname, building, source, member.communityId(), member.identityId(), member.memberId());
    }
}
