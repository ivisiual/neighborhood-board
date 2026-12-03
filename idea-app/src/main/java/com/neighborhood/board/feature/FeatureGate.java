package com.neighborhood.board.feature;

import com.neighborhood.board.security.ApiException;
import org.springframework.jdbc.core.namedparam.MapSqlParameterSource;
import org.springframework.jdbc.core.namedparam.NamedParameterJdbcTemplate;
import org.springframework.stereotype.Component;

import java.sql.Types;
import java.util.Set;
import java.util.UUID;

/** 预订、客服和留言共用同一行可锁定的功能开关。 */
@Component
public class FeatureGate {

    private final NamedParameterJdbcTemplate jdbc;

    public FeatureGate(NamedParameterJdbcTemplate jdbc) {
        this.jdbc = jdbc;
    }

    public Set<String> enabledCodes(UUID communityId) {
        return Set.copyOf(jdbc.queryForList("""
                SELECT code FROM board.feature_flag WHERE community_id = :community AND enabled
                """, new MapSqlParameterSource("community", communityId), String.class));
    }

    public void require(UUID communityId, String code) {
        var rows = jdbc.query("""
                SELECT enabled FROM board.feature_flag
                 WHERE community_id = :communityId AND code = :code
                 FOR SHARE
                """, new MapSqlParameterSource()
                .addValue("communityId", communityId, Types.OTHER)
                .addValue("code", code), (rs, row) -> rs.getBoolean("enabled"));
        if (rows.isEmpty() || !rows.get(0)) {
            throw ApiException.forbidden("FEATURE_DISABLED", "该功能目前关闭");
        }
    }
}
