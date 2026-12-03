package com.neighborhood.board.community;

import org.springframework.jdbc.core.namedparam.MapSqlParameterSource;
import org.springframework.jdbc.core.namedparam.NamedParameterJdbcTemplate;
import org.springframework.stereotype.Repository;

import java.sql.Types;
import java.util.Optional;
import java.util.UUID;

@Repository
public class MemberRepository {

    private final NamedParameterJdbcTemplate jdbc;

    public MemberRepository(NamedParameterJdbcTemplate jdbc) {
        this.jdbc = jdbc;
    }

    public Optional<MemberRow> findById(UUID memberId) {
        var params = new MapSqlParameterSource().addValue("id", memberId, Types.OTHER);
        var rows = jdbc.query("""
                SELECT id, community_id, identity_id, nickname, status
                  FROM board.member
                 WHERE id = :id
                """, params, (rs, row) -> new MemberRow(
                rs.getObject("id", UUID.class),
                rs.getObject("community_id", UUID.class),
                rs.getObject("identity_id", UUID.class),
                rs.getString("nickname"),
                rs.getString("status")));
        return rows.stream().findFirst();
    }
}
