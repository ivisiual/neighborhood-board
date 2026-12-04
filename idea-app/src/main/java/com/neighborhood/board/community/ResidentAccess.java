package com.neighborhood.board.community;

import com.neighborhood.board.security.ApiException;
import com.neighborhood.board.security.MemberPrincipal;
import org.springframework.jdbc.core.namedparam.MapSqlParameterSource;
import org.springframework.jdbc.core.namedparam.NamedParameterJdbcTemplate;

public final class ResidentAccess {
    private ResidentAccess() {}

    /** Use inside the transaction that reads or changes the resident's resource. */
    public static MapSqlParameterSource approved(NamedParameterJdbcTemplate jdbc, MemberPrincipal principal) {
        if (principal == null) throw ApiException.unauthorized();
        var params = new MapSqlParameterSource("community", principal.communityId()).addValue("member", principal.memberId());
        String status = jdbc.queryForList("""
                SELECT status FROM board.member WHERE community_id=:community AND id=:member FOR SHARE
                """, params, String.class).stream().findFirst().orElseThrow(ApiException::notFound);
        switch (status) {
            case "approved" -> { return params; }
            case "pending" -> throw ApiException.forbidden("MEMBER_PENDING", "住宅申请待审核");
            case "revoked" -> throw ApiException.forbidden("MEMBER_REVOKED", "当前成员资格已撤销");
            default -> throw ApiException.forbidden("FORBIDDEN", "缺少所需权限");
        }
    }
}
